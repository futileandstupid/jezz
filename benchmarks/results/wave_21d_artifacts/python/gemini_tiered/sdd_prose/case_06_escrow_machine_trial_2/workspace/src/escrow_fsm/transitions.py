"""Escrow initialization and table-driven finite state machine transitions."""

from __future__ import annotations

from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new funded escrow ledger with a positive integer principal in cents."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
        raise ValueError("principal_cents must be a positive integer >= 1")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _require_zero_amount(event: EscrowEvent) -> None:
    """Validate that an administrative event carries zero cents."""
    if event.amount_cents != 0:
        raise ValueError(
            f"{event.action.value} event requires amount_cents == 0, got {event.amount_cents}"
        )


def _require_disbursement_amount(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Validate that a disbursement amount is within [1, ledger.held_cents]."""
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.value} amount_cents ({event.amount_cents}) must be between "
            f"1 and held_cents ({ledger.held_cents})"
        )


def _set_state(
    ledger: EscrowLedger,
    event: EscrowEvent,
    target_state: EscrowState,
) -> EscrowLedger:
    """Validate zero amount and transition ledger to target_state."""
    _require_zero_amount(event)
    return ledger.model_copy(
        update={
            "state": target_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a funded ledger to frozen without altering balances."""
    return _set_state(ledger, event, EscrowState.FROZEN)


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a frozen ledger back to funded without altering balances."""
    return _set_state(ledger, event, EscrowState.FUNDED)


def _apply_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    """Apply a release or refund disbursement and close the ledger if held_cents hits zero."""
    _require_disbursement_amount(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    new_released = ledger.released_cents + (event.amount_cents if is_release else 0)
    new_refunded = ledger.refunded_cents + (0 if is_release else event.amount_cents)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release funds from a funded ledger."""
    return _apply_disbursement(ledger, event, is_release=True)


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund funds from a funded ledger."""
    return _apply_disbursement(ledger, event, is_release=False)


_TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently using table-driven FSM dispatch."""
    if event.event_id in ledger.applied_event_ids:
        return ledger

    handler = _TRANSITION_TABLE.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Transition ({ledger.state.value}, {event.action.value}) is not permitted"
        )
    return handler(ledger, event)
