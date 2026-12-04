"""State transition functions for the escrow milestone state machine."""

from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import (
    ActionKind,
    EscrowEvent,
    EscrowLedger,
    EscrowState,
)

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def _require_state(
    ledger: EscrowLedger,
    expected_state: EscrowState,
    action: ActionKind,
) -> None:
    """Validate that the ledger is in the expected state for the given action."""
    if ledger.state is not expected_state:
        msg = (
            f"action {action.value!r} requires state {expected_state.value!r}, "
            f"got {ledger.state.value!r}"
        )
        raise ValueError(msg)


def _require_zero_amount(event: EscrowEvent) -> None:
    """Validate that a control action carries zero amount_cents."""
    if event.amount_cents != 0:
        msg = (
            f"action {event.action.value!r} requires amount_cents == 0, "
            f"got {event.amount_cents}"
        )
        raise ValueError(msg)


def _require_payout_amount(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Validate that a payout action amount is within [1, held_cents]."""
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = (
            f"action {event.action.value!r} requires 1 <= amount_cents <= "
            f"{ledger.held_cents}, got {event.amount_cents}"
        )
        raise ValueError(msg)


def _apply_control_transition(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    expected_state: EscrowState,
    next_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN states with zero amount."""
    _require_state(ledger, expected_state, event.action)
    _require_zero_amount(event)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release or refund funds from a FUNDED escrow ledger."""
    _require_state(ledger, EscrowState.FUNDED, event.action)
    _require_payout_amount(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    released_delta = event.amount_cents if event.action is ActionKind.RELEASE else 0
    refunded_delta = event.amount_cents if event.action is ActionKind.REFUND else 0
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents + released_delta,
        refunded_cents=ledger.refunded_cents + refunded_delta,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = (
    MappingProxyType(
        {
            ActionKind.FREEZE: lambda ledger, event: _apply_control_transition(
                ledger,
                event,
                expected_state=EscrowState.FUNDED,
                next_state=EscrowState.FROZEN,
            ),
            ActionKind.UNFREEZE: lambda ledger, event: _apply_control_transition(
                ledger,
                event,
                expected_state=EscrowState.FROZEN,
                next_state=EscrowState.FUNDED,
            ),
            ActionKind.RELEASE: _apply_payout,
            ActionKind.REFUND: _apply_payout,
        }
    )
)


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda principal_cents, result: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.released_cents == 0
        and result.refunded_cents == 0
        and result.state is EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Open a new FUNDED escrow ledger with the given principal in cents."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


@icontract.ensure(
    lambda ledger, result: result.principal_cents == ledger.principal_cents
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently, enforcing state and amount guards."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state is EscrowState.CLOSED:
        msg = f"cannot apply unseen event {event.event_id!r} to CLOSED escrow"
        raise ValueError(msg)
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        msg = f"unsupported escrow action: {event.action!r}"
        raise ValueError(msg)
    return handler(ledger, event)
