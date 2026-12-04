from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
        raise ValueError(f"principal_cents must be an integer >= 1, got {principal_cents!r}")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_state_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    expected_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN states for zero-amount control events."""
    if ledger.state != expected_state:
        raise ValueError(
            f"Action {event.action.value!r} requires state {expected_state.value!r}, "
            f"but ledger is in {ledger.state.value!r}"
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"Control action {event.action.value!r} requires amount_cents == 0, "
            f"got {event.amount_cents}"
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
    return _apply_state_toggle(ledger, event, EscrowState.FUNDED, EscrowState.FROZEN)


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_state_toggle(ledger, event, EscrowState.FROZEN, EscrowState.FUNDED)


def _apply_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    """Apply a release or refund disbursement from a FUNDED escrow ledger."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Disbursement action {event.action.value!r} requires state 'funded', "
            f"but ledger is in {ledger.state.value!r}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Disbursement amount_cents must be between 1 and held_cents ({ledger.held_cents}), "
            f"got {event.amount_cents}"
        )
    next_held = ledger.held_cents - event.amount_cents
    next_state = EscrowState.CLOSED if next_held == 0 else EscrowState.FUNDED
    next_released = ledger.released_cents + (event.amount_cents if is_release else 0)
    next_refunded = ledger.refunded_cents + (0 if is_release else event.amount_cents)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=next_held,
        released_cents=next_released,
        refunded_cents=next_refunded,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_disbursement(ledger, event, is_release=True)


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_disbursement(ledger, event, is_release=False)


_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_release,
    ActionKind.REFUND: _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Purely apply an EscrowEvent to an EscrowLedger with idempotency and state guards."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event {event.event_id!r} to a closed escrow ledger"
        )
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}")
    return handler(ledger, event)
