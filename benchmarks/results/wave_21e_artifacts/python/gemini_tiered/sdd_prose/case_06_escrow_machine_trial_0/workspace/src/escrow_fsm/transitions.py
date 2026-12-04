from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int):
        raise ValueError("principal_cents must be a strictly positive integer.")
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


def _validate_disbursement(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Validate state and cent bounds for RELEASE and REFUND transitions."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Cannot apply {event.action.value} in state '{ledger.state.value}'; "
            f"ledger must be '{EscrowState.FUNDED.value}'."
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.value} amount_cents must be between 1 and "
            f"held_cents ({ledger.held_cents}), got {event.amount_cents}."
        )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED ledger to FROZEN on a zero-amount FREEZE event."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Cannot freeze ledger in state '{ledger.state.value}'; "
            f"ledger must be '{EscrowState.FUNDED.value}'."
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"freeze event must have amount_cents == 0, got {event.amount_cents}."
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN ledger back to FUNDED on a zero-amount UNFREEZE event."""
    if ledger.state != EscrowState.FROZEN:
        raise ValueError(
            f"Cannot unfreeze ledger in state '{ledger.state.value}'; "
            f"ledger must be '{EscrowState.FROZEN.value}'."
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"unfreeze event must have amount_cents == 0, got {event.amount_cents}."
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Disburse held cents to released_cents, closing the ledger if held_cents hits zero."""
    _validate_disbursement(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=ledger.refunded_cents,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Disburse held cents to refunded_cents, closing the ledger if held_cents hits zero."""
    _validate_disbursement(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_refunded = ledger.refunded_cents + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_ACTION_HANDLERS: dict[ActionKind, TransitionHandler] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_release,
    ActionKind.REFUND: _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently to an EscrowLedger without mutating the input."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event '{event.event_id}' to a CLOSED escrow ledger."
        )
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}.")
    return handler(ledger, event)
