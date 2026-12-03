"""State initialization and deterministic transitions for the escrow FSM."""

from collections.abc import Callable
from typing import Literal

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a positive integer principal."""
    # Guard against bool because isinstance(True, int) is True in Python.
    if (
        isinstance(principal_cents, bool)
        or not isinstance(principal_cents, int)
        or principal_cents < 1
    ):
        raise ValueError("principal_cents must be a positive integer (>= 1)")

    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_status_change(
    ledger: EscrowLedger,
    event: EscrowEvent,
    target_state: EscrowState,
) -> EscrowLedger:
    """Apply a zero-cent status toggle (FREEZE or UNFREEZE) to the ledger."""
    if event.amount_cents != 0:
        raise ValueError(f"{event.action} requires amount_cents == 0")

    return ledger.model_copy(
        update={
            "state": target_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED ledger to FROZEN."""
    return _apply_status_change(ledger, event, EscrowState.FROZEN)


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN ledger back to FUNDED."""
    return _apply_status_change(ledger, event, EscrowState.FUNDED)


def _apply_settlement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    credit_field: Literal["released_cents", "refunded_cents"],
) -> EscrowLedger:
    """Apply a positive integer RELEASE or REFUND while conserving principal cents."""
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            "Settlement amount_cents must satisfy 1 <= amount_cents <= held_cents"
        )

    new_held = ledger.held_cents - event.amount_cents
    current_credit = (
        ledger.released_cents
        if credit_field == "released_cents"
        else ledger.refunded_cents
    )
    new_credit = current_credit + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED

    return ledger.model_copy(
        update={
            "held_cents": new_held,
            credit_field: new_credit,
            "state": new_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release held cents to released_cents."""
    return _apply_settlement(ledger, event, credit_field="released_cents")


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund held cents to refunded_cents."""
    return _apply_settlement(ledger, event, credit_field="refunded_cents")


_TRANSITION_HANDLERS: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _apply_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _apply_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _apply_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _apply_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently and deterministically to an EscrowLedger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger

    if ledger.state == EscrowState.CLOSED:
        raise ValueError("Cannot apply unseen event to a CLOSED escrow ledger")

    handler = _TRANSITION_HANDLERS.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Invalid transition: action '{event.action}' is not permitted in state '{ledger.state}'"
        )

    return handler(ledger, event)
