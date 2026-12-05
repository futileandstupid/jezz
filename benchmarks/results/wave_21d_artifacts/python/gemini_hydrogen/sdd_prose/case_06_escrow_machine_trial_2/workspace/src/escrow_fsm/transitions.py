"""Pure state transition functions for the Escrow FSM."""

from collections.abc import Callable
from typing import Literal

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Open a new FUNDED escrow ledger with the given strictly positive principal in cents."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
        raise ValueError("principal_cents must be an integer >= 1")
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
    *,
    expected_state: EscrowState,
    next_state: EscrowState,
) -> EscrowLedger:
    """Toggle ledger state between FUNDED and FROZEN for zero-amount control events."""
    if ledger.state != expected_state:
        raise ValueError(
            f"Action {event.action.value!r} requires state {expected_state.value!r}, got {ledger.state.value!r}"
        )
    if event.amount_cents != 0:
        raise ValueError(f"Action {event.action.value!r} requires amount_cents == 0, got {event.amount_cents}")
    return ledger.model_copy(
        update={
            "state": next_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Freeze a FUNDED ledger into FROZEN."""
    return _apply_state_toggle(
        ledger,
        event,
        expected_state=EscrowState.FUNDED,
        next_state=EscrowState.FROZEN,
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Unfreeze a FROZEN ledger back to FUNDED."""
    return _apply_state_toggle(
        ledger,
        event,
        expected_state=EscrowState.FROZEN,
        next_state=EscrowState.FUNDED,
    )


def _apply_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    balance_field: Literal["released_cents", "refunded_cents"],
) -> EscrowLedger:
    """Disburse a positive integer cent amount from held_cents while FUNDED, closing if exhausted."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Action {event.action.value!r} requires state {EscrowState.FUNDED.value!r}, got {ledger.state.value!r}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Disbursement amount_cents ({event.amount_cents}) must be between 1 and held_cents ({ledger.held_cents})"
        )
    new_held = ledger.held_cents - event.amount_cents
    current_balance: int = getattr(ledger, balance_field)
    new_balance = current_balance + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return ledger.model_copy(
        update={
            "held_cents": new_held,
            balance_field: new_balance,
            "state": new_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release held funds to released_cents."""
    return _apply_disbursement(ledger, event, balance_field="released_cents")


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund held funds to refunded_cents."""
    return _apply_disbursement(ledger, event, balance_field="refunded_cents")


_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
    ActionKind.FREEZE: _apply_freeze,
    ActionKind.UNFREEZE: _apply_unfreeze,
    ActionKind.RELEASE: _apply_release,
    ActionKind.REFUND: _apply_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently and deterministically to an EscrowLedger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(f"Cannot apply unseen event {event.event_id!r} to a closed ledger")
    handler = _ACTION_HANDLERS[event.action]
    return handler(ledger, event)
