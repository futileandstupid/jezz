"""Escrow initialization, state-machine guards, idempotency, and cent-conserving transitions."""

from collections.abc import Callable
from functools import partial
from typing import Literal

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Open a new FUNDED escrow ledger with a strictly positive integer principal in cents."""
    if type(principal_cents) is not int or principal_cents < 1:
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
    required_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN states when amount_cents is zero."""
    if ledger.state != required_state:
        raise ValueError(
            f"Action {event.action.value!r} requires state {required_state.value!r}, "
            f"got {ledger.state.value!r}"
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"Action {event.action.value!r} requires amount_cents == 0, got {event.amount_cents}"
        )
    return ledger.model_copy(
        update={
            "state": target_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_settlement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    target_field: Literal["released_cents", "refunded_cents"],
) -> EscrowLedger:
    """Apply a RELEASE or REFUND settlement while conserving total principal cents."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Action {event.action.value!r} requires state {EscrowState.FUNDED.value!r}, "
            f"got {ledger.state.value!r}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Action {event.action.value!r} requires 1 <= amount_cents <= {ledger.held_cents}, "
            f"got {event.amount_cents}"
        )
    new_held = ledger.held_cents - event.amount_cents
    new_settled = getattr(ledger, target_field) + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return ledger.model_copy(
        update={
            "held_cents": new_held,
            target_field: new_settled,
            "state": new_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
    ActionKind.FREEZE: partial(
        _apply_state_toggle,
        required_state=EscrowState.FUNDED,
        target_state=EscrowState.FROZEN,
    ),
    ActionKind.UNFREEZE: partial(
        _apply_state_toggle,
        required_state=EscrowState.FROZEN,
        target_state=EscrowState.FUNDED,
    ),
    ActionKind.RELEASE: partial(_apply_settlement, target_field="released_cents"),
    ActionKind.REFUND: partial(_apply_settlement, target_field="refunded_cents"),
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently and deterministically to an EscrowLedger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(f"Cannot apply unseen event {event.event_id!r} to a CLOSED escrow ledger")
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}")
    return handler(ledger, event)
