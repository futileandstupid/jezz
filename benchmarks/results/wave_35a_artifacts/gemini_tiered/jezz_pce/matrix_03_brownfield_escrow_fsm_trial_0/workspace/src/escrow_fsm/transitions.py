"""Pure state transitions for the escrow milestone state machine."""

from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract

from escrow_fsm.contracts import (
    ActionKind,
    EscrowEvent,
    EscrowLedger,
    EscrowState,
)
from jezz.guards import PositiveInt, jezz_callable

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def _apply_state_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    required_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    if ledger.state != required_state:
        raise ValueError(
            f"Action {event.action.value!r} requires state {required_state.value!r}, "
            f"got {ledger.state.value!r}."
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"Action {event.action.value!r} requires amount_cents == 0, "
            f"got {event.amount_cents}."
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=target_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Action {event.action.value!r} requires state 'funded', "
            f"got {ledger.state.value!r}."
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Action {event.action.value!r} requires 1 <= amount_cents <= "
            f"{ledger.held_cents}, got {event.amount_cents}."
        )
    next_held = ledger.held_cents - event.amount_cents
    next_state = EscrowState.CLOSED if next_held == 0 else EscrowState.FUNDED
    next_released = ledger.released_cents + (event.amount_cents if is_release else 0)
    next_refunded = ledger.refunded_cents + (0 if is_release else event.amount_cents)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=next_held,
        released_cents=next_released,
        refunded_cents=next_refunded,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_state_toggle(
        ledger,
        event,
        required_state=EscrowState.FUNDED,
        target_state=EscrowState.FROZEN,
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_state_toggle(
        ledger,
        event,
        required_state=EscrowState.FROZEN,
        target_state=EscrowState.FUNDED,
    )


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_payout(ledger, event, is_release=True)


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_payout(ledger, event, is_release=False)


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, TransitionHandler]] = (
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
    lambda principal_cents, result: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.state == EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Initialize a new funded escrow ledger with the given positive principal."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


@icontract.ensure(
    lambda ledger, event, result: (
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
            f"Cannot apply unseen event {event.event_id!r} to CLOSED ledger."
        )
    handler = _ACTION_HANDLERS[event.action]
    return handler(ledger, event)
