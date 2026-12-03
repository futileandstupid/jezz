"""Pure state transition functions for the Escrow Finite State Machine."""

from collections.abc import Callable
from functools import partial

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or principal_cents < 1:
        raise ValueError("principal_cents must be a positive integer >= 1")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED ledger to FROZEN on a zero-amount FREEZE event."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"Cannot freeze escrow in state {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError("FREEZE event must have amount_cents == 0")
    return ledger.model_copy(
        update={
            "state": EscrowState.FROZEN,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN ledger to FUNDED on a zero-amount UNFREEZE event."""
    if ledger.state != EscrowState.FROZEN:
        raise ValueError(f"Cannot unfreeze escrow in state {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError("UNFREEZE event must have amount_cents == 0")
    return ledger.model_copy(
        update={
            "state": EscrowState.FUNDED,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _handle_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_refund: bool,
) -> EscrowLedger:
    """Apply a RELEASE or REFUND disbursement in exact integer cents."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"Cannot apply {event.action} in state {ledger.state}")
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Disbursement amount_cents={event.amount_cents} must be in [1, {ledger.held_cents}]"
        )

    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + (0 if is_refund else event.amount_cents)
    new_refunded = ledger.refunded_cents + (event.amount_cents if is_refund else 0)
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED

    return ledger.model_copy(
        update={
            "held_cents": new_held,
            "released_cents": new_released,
            "refunded_cents": new_refunded,
            "state": new_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: partial(_handle_disbursement, is_refund=False),
    ActionKind.REFUND: partial(_handle_disbursement, is_refund=True),
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent to an EscrowLedger idempotently and deterministically."""
    if event.event_id in ledger.applied_event_ids:
        return ledger

    if ledger.state == EscrowState.CLOSED:
        raise ValueError("Cannot apply unseen event to a closed escrow ledger")

    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action}")

    updated = handler(ledger, event)
    if updated.held_cents + updated.released_cents + updated.refunded_cents != updated.principal_cents:
        raise ValueError("Cent conservation invariant violated")
    return updated
