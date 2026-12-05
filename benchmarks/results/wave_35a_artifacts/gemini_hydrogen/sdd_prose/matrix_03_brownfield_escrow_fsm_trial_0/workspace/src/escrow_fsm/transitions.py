"""Pure state transition functions for the deterministic escrow FSM."""

from collections.abc import Callable
from typing import Literal

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new funded escrow ledger with exact integer principal cents."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
        raise ValueError(f"principal_cents must be a positive integer >= 1, got {principal_cents!r}")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a funded ledger to frozen when amount_cents is zero."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"Cannot freeze escrow in state {ledger.state!r}")
    if event.amount_cents != 0:
        raise ValueError(f"Freeze event must have amount_cents == 0, got {event.amount_cents}")
    return ledger.model_copy(
        update={
            "state": EscrowState.FROZEN,
            "applied_event_ids": ledger.applied_event_ids + (event.event_id,),
        }
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a frozen ledger back to funded when amount_cents is zero."""
    if ledger.state != EscrowState.FROZEN:
        raise ValueError(f"Cannot unfreeze escrow in state {ledger.state!r}")
    if event.amount_cents != 0:
        raise ValueError(f"Unfreeze event must have amount_cents == 0, got {event.amount_cents}")
    return ledger.model_copy(
        update={
            "state": EscrowState.FUNDED,
            "applied_event_ids": ledger.applied_event_ids + (event.event_id,),
        }
    )


def _apply_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    target_field: Literal["released_cents", "refunded_cents"],
) -> EscrowLedger:
    """Apply a release or refund disbursement while preserving exact cent conservation."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"Cannot {event.action.value} funds in state {ledger.state!r}")
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.value} amount_cents must be between 1 and held_cents ({ledger.held_cents}), "
            f"got {event.amount_cents}"
        )
    new_held = ledger.held_cents - event.amount_cents
    current_disbursed: int = getattr(ledger, target_field)
    new_disbursed = current_disbursed + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return ledger.model_copy(
        update={
            "held_cents": new_held,
            target_field: new_disbursed,
            "state": new_state,
            "applied_event_ids": ledger.applied_event_ids + (event.event_id,),
        }
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release held cents to the payee."""
    return _apply_disbursement(ledger, event, target_field="released_cents")


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund held cents to the payer."""
    return _apply_disbursement(ledger, event, target_field="refunded_cents")


_TRANSITION_HANDLERS: dict[ActionKind, TransitionHandler] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_release,
    ActionKind.REFUND: _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event to a ledger with idempotency and strict state validation."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(f"Cannot apply unseen event {event.event_id!r} to a closed escrow ledger")
    handler = _TRANSITION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}")
    return handler(ledger, event)
