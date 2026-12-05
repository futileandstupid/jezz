from __future__ import annotations

from collections.abc import Callable
from typing import Final

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int):
        raise ValueError(
            f"principal_cents must be an int, got {type(principal_cents).__name__}"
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


def _require_zero_amount(action: ActionKind, amount_cents: int) -> None:
    if amount_cents != 0:
        raise ValueError(
            f"{action.value.upper()} action requires amount_cents == 0, got {amount_cents}"
        )


def _require_disbursement_amount(
    action: ActionKind,
    amount_cents: int,
    held_cents: int,
) -> None:
    if amount_cents < 1:
        raise ValueError(
            f"{action.value.upper()} action requires amount_cents >= 1, got {amount_cents}"
        )
    if amount_cents > held_cents:
        raise ValueError(
            f"{action.value.upper()} amount_cents ({amount_cents}) exceeds "
            f"held_cents ({held_cents})"
        )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _require_zero_amount(event.action, event.amount_cents)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=ledger.applied_event_ids + (event.event_id,),
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _require_zero_amount(event.action, event.amount_cents)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=ledger.applied_event_ids + (event.event_id,),
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _require_disbursement_amount(event.action, event.amount_cents, ledger.held_cents)
    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=ledger.refunded_cents,
        state=new_state,
        applied_event_ids=ledger.applied_event_ids + (event.event_id,),
    )


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _require_disbursement_amount(event.action, event.amount_cents, ledger.held_cents)
    new_held = ledger.held_cents - event.amount_cents
    new_refunded = ledger.refunded_cents + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=ledger.applied_event_ids + (event.event_id,),
    )


_TRANSITION_TABLE: Final[dict[tuple[EscrowState, ActionKind], TransitionHandler]] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently using the FSM transition table."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    handler = _TRANSITION_TABLE.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Illegal transition: cannot apply action {event.action.value!r} "
            f"while ledger is in state {ledger.state.value!r}"
        )
    return handler(ledger, event)
