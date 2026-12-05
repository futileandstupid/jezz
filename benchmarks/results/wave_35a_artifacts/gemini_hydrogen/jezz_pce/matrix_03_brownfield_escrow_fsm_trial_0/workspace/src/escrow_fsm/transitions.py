"""State transition functions for the escrow milestone state machine."""

from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def _require_state_and_zero_amount(
    ledger: EscrowLedger, event: EscrowEvent, expected_state: EscrowState
) -> None:
    if ledger.state != expected_state:
        raise ValueError(
            f"Action {event.action} requires state {expected_state}, got {ledger.state}"
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"Action {event.action} requires amount_cents == 0, got {event.amount_cents}"
        )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _require_state_and_zero_amount(ledger, event, EscrowState.FUNDED)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _require_state_and_zero_amount(ledger, event, EscrowState.FROZEN)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(
    ledger: EscrowLedger, event: EscrowEvent, *, is_release: bool
) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Action {event.action} requires state {EscrowState.FUNDED}, got {ledger.state}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Invalid payout amount {event.amount_cents} for held_cents={ledger.held_cents}"
        )
    new_held = ledger.held_cents - event.amount_cents
    new_released = (
        ledger.released_cents + event.amount_cents if is_release else ledger.released_cents
    )
    new_refunded = (
        ledger.refunded_cents if is_release else ledger.refunded_cents + event.amount_cents
    )
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_payout(ledger, event, is_release=True)


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_payout(ledger, event, is_release=False)


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = (
    MappingProxyType(
        {
            ActionKind.FREEZE: _apply_freeze,
            ActionKind.UNFREEZE: _apply_unfreeze,
            ActionKind.RELEASE: _apply_release,
            ActionKind.REFUND: _apply_refund,
        }
    )
)


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.state == EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Initialize a new funded escrow ledger with the given principal."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
    )


@icontract.ensure(
    lambda result, ledger: result.principal_cents == ledger.principal_cents
)
@icontract.ensure(
    lambda result, ledger, event: (
        result == ledger
        if event.event_id in ledger.applied_event_ids
        else event.event_id in result.applied_event_ids
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently, enforcing state and amount invariants."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event {event.event_id} to CLOSED escrow ledger"
        )
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action}")
    return handler(ledger, event)
