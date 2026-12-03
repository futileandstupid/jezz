"""Escrow ledger opening and table-driven finite state machine transitions."""

from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Open a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
        raise ValueError(
            f"principal_cents must be an exact int >= 1, got {principal_cents!r}."
        )
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _handle_control_transition(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    target_state: EscrowState,
) -> EscrowLedger:
    if event.amount_cents != 0:
        raise ValueError(
            f"{event.action.upper()} requires amount_cents == 0, got {event.amount_cents}."
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=target_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED ledger to FROZEN on a zero-cent FREEZE event."""
    return _handle_control_transition(ledger, event, target_state=EscrowState.FROZEN)


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN ledger to FUNDED on a zero-cent UNFREEZE event."""
    return _handle_control_transition(ledger, event, target_state=EscrowState.FUNDED)


def _handle_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.upper()} amount_cents must be between 1 and {ledger.held_cents}, "
            f"got {event.amount_cents}."
        )
    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + (event.amount_cents if is_release else 0)
    new_refunded = ledger.refunded_cents + (0 if is_release else event.amount_cents)
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Disburse held cents to released_cents, closing the ledger if held_cents reaches zero."""
    return _handle_disbursement(ledger, event, is_release=True)


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Disburse held cents to refunded_cents, closing the ledger if held_cents reaches zero."""
    return _handle_disbursement(ledger, event, is_release=False)


_TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently via the static FSM transition table."""
    if event.event_id in ledger.applied_event_ids:
        return ledger

    handler = _TRANSITION_TABLE.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Cannot apply action '{event.action}' to escrow ledger in state '{ledger.state}'."
        )

    return handler(ledger, event)
