"""Pure state transition functions for the Escrow Finite State Machine."""

from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with the given positive integer principal."""
    if not isinstance(principal_cents, int) or isinstance(principal_cents, bool) or principal_cents < 1:
        raise ValueError(f"principal_cents must be an integer >= 1, got {principal_cents!r}.")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_status_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    expected_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN without altering balances."""
    if ledger.state != expected_state:
        raise ValueError(
            f"Cannot apply {event.action.value} when escrow is in state '{ledger.state.value}'; "
            f"expected '{expected_state.value}'."
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"{event.action.value} requires amount_cents == 0, got {event.amount_cents}."
        )
    return ledger.model_copy(
        update={
            "state": target_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_fund_movement(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a RELEASE or REFUND movement using exact integer-cent arithmetic."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Cannot {event.action.value} funds when escrow is in state '{ledger.state.value}'."
        )
    if event.amount_cents < 1:
        raise ValueError(
            f"{event.action.value} amount_cents must be >= 1, got {event.amount_cents}."
        )
    if event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Insufficient held_cents ({ledger.held_cents}) for {event.action.value} "
            f"of {event.amount_cents}."
        )

    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + (
        event.amount_cents if event.action == ActionKind.RELEASE else 0
    )
    new_refunded = ledger.refunded_cents + (
        event.amount_cents if event.action == ActionKind.REFUND else 0
    )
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
    ActionKind.FREEZE: lambda ledger, event: _apply_status_toggle(
        ledger, event, expected_state=EscrowState.FUNDED, target_state=EscrowState.FROZEN
    ),
    ActionKind.UNFREEZE: lambda ledger, event: _apply_status_toggle(
        ledger, event, expected_state=EscrowState.FROZEN, target_state=EscrowState.FUNDED
    ),
    ActionKind.RELEASE: _apply_fund_movement,
    ActionKind.REFUND: _apply_fund_movement,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently to an EscrowLedger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event '{event.event_id}' to a closed escrow."
        )
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}.")
    return handler(ledger, event)
