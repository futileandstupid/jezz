"""Pure state-transition functions for the Escrow Finite State Machine."""

from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
        raise ValueError("principal_cents must be a positive integer")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED:
        raise ValueError("FREEZE requires ledger to be in FUNDED state")
    if event.amount_cents != 0:
        raise ValueError("FREEZE requires amount_cents == 0")
    return ledger.model_copy(
        update={
            "state": EscrowState.FROZEN,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if ledger.state != EscrowState.FROZEN:
        raise ValueError("UNFREEZE requires ledger to be in FROZEN state")
    if event.amount_cents != 0:
        raise ValueError("UNFREEZE requires amount_cents == 0")
    return ledger.model_copy(
        update={
            "state": EscrowState.FUNDED,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_settlement(ledger: EscrowLedger, event: EscrowEvent, *, is_release: bool) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED:
        raise ValueError("Settlement actions require ledger to be in FUNDED state")
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError("Settlement amount_cents must be between 1 and held_cents")

    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    balance_field = "released_cents" if is_release else "refunded_cents"
    current_balance = ledger.released_cents if is_release else ledger.refunded_cents

    return ledger.model_copy(
        update={
            "held_cents": new_held,
            balance_field: current_balance + event.amount_cents,
            "state": new_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_settlement(ledger, event, is_release=True)


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_settlement(ledger, event, is_release=False)


_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
    ActionKind.FREEZE: _apply_freeze,
    ActionKind.UNFREEZE: _apply_unfreeze,
    ActionKind.RELEASE: _apply_release,
    ActionKind.REFUND: _apply_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent to an EscrowLedger idempotently and deterministically."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError("Cannot apply unseen event to a closed escrow ledger")

    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported action: {event.action}")
    return handler(ledger, event)
