from __future__ import annotations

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


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a funded ledger to frozen when amount_cents is zero."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"FREEZE requires FUNDED state, got {ledger.state.value!r}"
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"FREEZE requires amount_cents == 0, got {event.amount_cents}"
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a frozen ledger back to funded when amount_cents is zero."""
    if ledger.state != EscrowState.FROZEN:
        raise ValueError(
            f"UNFREEZE requires FROZEN state, got {ledger.state.value!r}"
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"UNFREEZE requires amount_cents == 0, got {event.amount_cents}"
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release or refund held funds on a funded ledger, closing if held hits zero."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"{event.action.value.upper()} requires FUNDED state, got {ledger.state.value!r}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.value.upper()} amount {event.amount_cents} out of range [1, {ledger.held_cents}]"
        )
    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    new_released = (
        ledger.released_cents + event.amount_cents
        if event.action == ActionKind.RELEASE
        else ledger.released_cents
    )
    new_refunded = (
        ledger.refunded_cents + event.amount_cents
        if event.action == ActionKind.REFUND
        else ledger.refunded_cents
    )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_TRANSITION_HANDLERS: Final[MappingProxyType[ActionKind, TransitionHandler]] = (
    MappingProxyType(
        {
            ActionKind.FREEZE: _apply_freeze,
            ActionKind.UNFREEZE: _apply_unfreeze,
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
        and result.state == EscrowState.FUNDED
        and result.applied_event_ids == ()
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


@icontract.require(
    lambda ledger, event: (
        event.event_id in ledger.applied_event_ids
        or ledger.state != EscrowState.CLOSED
    ),
)
@icontract.ensure(
    lambda ledger, result: (
        result.principal_cents == ledger.principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents
        == result.principal_cents
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an idempotent state-transition event to an escrow ledger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Closed escrow ledger rejects unseen event {event.event_id!r}"
        )
    handler = _TRANSITION_HANDLERS[event.action]
    return handler(ledger, event)
