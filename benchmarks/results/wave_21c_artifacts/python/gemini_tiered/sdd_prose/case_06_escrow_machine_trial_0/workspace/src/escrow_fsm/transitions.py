"""Pure FSM opening and state transition logic for escrow ledgers."""

from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int):
        raise ValueError(
            f"principal_cents must be an exact int >= 1, got {type(principal_cents).__name__}"
        )
    if principal_cents < 1:
        raise ValueError(f"principal_cents must be >= 1, got {principal_cents}")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _validate_funded_monetary_event(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Ensure monetary transitions occur only in FUNDED state with valid positive bounds."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Action '{event.action}' requires state FUNDED, got {ledger.state}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Action '{event.action}' amount_cents={event.amount_cents} "
            f"out of bounds [1, {ledger.held_cents}]"
        )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED ledger to FROZEN on a zero-amount FREEZE event."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"FREEZE requires state FUNDED, got {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError(f"FREEZE requires amount_cents == 0, got {event.amount_cents}")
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
        raise ValueError(f"UNFREEZE requires state FROZEN, got {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError(f"UNFREEZE requires amount_cents == 0, got {event.amount_cents}")
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release held cents from a FUNDED ledger, closing iff held_cents reaches 0."""
    _validate_funded_monetary_event(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + event.amount_cents
    next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=ledger.refunded_cents,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund held cents from a FUNDED ledger, closing iff held_cents reaches 0."""
    _validate_funded_monetary_event(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_refunded = ledger.refunded_cents + event.amount_cents
    next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents,
        refunded_cents=new_refunded,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_ACTION_HANDLERS: dict[ActionKind, _TransitionHandler] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_release,
    ActionKind.REFUND: _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently and deterministically to an EscrowLedger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event '{event.event_id}' to a closed escrow ledger"
        )
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}")
    return handler(ledger, event)
