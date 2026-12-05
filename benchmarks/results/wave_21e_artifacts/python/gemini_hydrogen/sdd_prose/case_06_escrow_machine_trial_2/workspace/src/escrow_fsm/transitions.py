"""Finite state machine transitions and idempotency guards for escrow_fsm."""

from collections.abc import Callable
from functools import partial
from typing import Literal

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a FUNDED escrow ledger with principal_cents >= 1."""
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
    *,
    next_state: EscrowState,
) -> EscrowLedger:
    """Toggle escrow state for zero-amount freeze/unfreeze actions."""
    if event.amount_cents != 0:
        raise ValueError(f"{event.action} requires amount_cents == 0, got {event.amount_cents}")
    return ledger.model_copy(
        update={
            "state": next_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_payout(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    target_field: Literal["released_cents", "refunded_cents"],
) -> EscrowLedger:
    """Apply a positive integer release or refund payout and close when held reaches zero."""
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action} amount_cents must be between 1 and held_cents "
            f"({ledger.held_cents}), got {event.amount_cents}"
        )
    new_held = ledger.held_cents - event.amount_cents
    next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    released_cents = ledger.released_cents + (
        event.amount_cents if target_field == "released_cents" else 0
    )
    refunded_cents = ledger.refunded_cents + (
        event.amount_cents if target_field == "refunded_cents" else 0
    )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=released_cents,
        refunded_cents=refunded_cents,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_TRANSITION_HANDLERS: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): partial(
        _apply_state_toggle, next_state=EscrowState.FROZEN
    ),
    (EscrowState.FROZEN, ActionKind.UNFREEZE): partial(
        _apply_state_toggle, next_state=EscrowState.FUNDED
    ),
    (EscrowState.FUNDED, ActionKind.RELEASE): partial(
        _apply_payout, target_field="released_cents"
    ),
    (EscrowState.FUNDED, ActionKind.REFUND): partial(
        _apply_payout, target_field="refunded_cents"
    ),
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a single EscrowEvent to an EscrowLedger, enforcing FSM rules and idempotency."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError("Cannot apply unseen event to a closed escrow ledger")
    handler = _TRANSITION_HANDLERS.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Invalid transition: action={event.action!r} is not allowed in state={ledger.state!r}"
        )
    return handler(ledger, event)
