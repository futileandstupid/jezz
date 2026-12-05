"""Escrow initialization and pure table-driven FSM transitions."""

from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int):
        raise ValueError(
            f"principal_cents must be an exact int >= 1, got {type(principal_cents).__name__}."
        )
    if principal_cents < 1:
        raise ValueError(f"principal_cents must be >= 1, got {principal_cents}.")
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
    required_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    if ledger.state != required_state:
        raise ValueError(
            f"Cannot apply {event.action.value} in state {ledger.state.value}; "
            f"expected {required_state.value}."
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"{event.action.value} requires amount_cents == 0, got {event.amount_cents}."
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
    return _handle_control_transition(
        ledger,
        event,
        required_state=EscrowState.FUNDED,
        target_state=EscrowState.FROZEN,
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _handle_control_transition(
        ledger,
        event,
        required_state=EscrowState.FROZEN,
        target_state=EscrowState.FUNDED,
    )


def _apply_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    release_delta: int,
    refund_delta: int,
) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Cannot apply {event.action.value} in state {ledger.state.value}; "
            f"expected {EscrowState.FUNDED.value}."
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.value} amount_cents must be between 1 and held_cents "
            f"({ledger.held_cents}), got {event.amount_cents}."
        )
    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents + release_delta,
        refunded_cents=ledger.refunded_cents + refund_delta,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_disbursement(
        ledger,
        event,
        release_delta=event.amount_cents,
        refund_delta=0,
    )


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_disbursement(
        ledger,
        event,
        release_delta=0,
        refund_delta=event.amount_cents,
    )


_ACTION_HANDLERS: dict[ActionKind, _TransitionHandler] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_release,
    ActionKind.REFUND: _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a single EscrowEvent to an EscrowLedger idempotently without mutating input."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event '{event.event_id}' ({event.action.value}) "
            "to a CLOSED escrow ledger."
        )
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}.")
    return handler(ledger, event)
