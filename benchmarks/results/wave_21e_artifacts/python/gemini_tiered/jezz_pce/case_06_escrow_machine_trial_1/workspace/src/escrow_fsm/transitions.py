"""State transition functions for the escrow milestone state machine."""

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


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a funded ledger to frozen when amount is zero."""
    if ledger.state != EscrowState.FUNDED:
        msg = f"FREEZE requires FUNDED state, got {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents != 0:
        msg = f"FREEZE requires amount_cents == 0, got {event.amount_cents}"
        raise ValueError(msg)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a frozen ledger back to funded when amount is zero."""
    if ledger.state != EscrowState.FROZEN:
        msg = f"UNFREEZE requires FROZEN state, got {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents != 0:
        msg = f"UNFREEZE requires amount_cents == 0, got {event.amount_cents}"
        raise ValueError(msg)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a release or refund payout against held funds in a funded ledger."""
    if ledger.state != EscrowState.FUNDED:
        msg = f"{event.action!r} requires FUNDED state, got {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = (
            f"{event.action!r} requires 1 <= amount_cents <= {ledger.held_cents}, "
            f"got {event.amount_cents}"
        )
        raise ValueError(msg)
    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    is_release = event.action == ActionKind.RELEASE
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


_ACTION_HANDLERS: Final[
    MappingProxyType[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]]
] = MappingProxyType(
    {
        ActionKind.FREEZE: _apply_freeze,
        ActionKind.UNFREEZE: _apply_unfreeze,
        ActionKind.RELEASE: _apply_payout,
        ActionKind.REFUND: _apply_payout,
    }
)


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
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
    """Create a newly funded escrow ledger for the given positive principal."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
    )


@icontract.ensure(
    lambda ledger, event, result: (
        result == ledger
        if event.event_id in ledger.applied_event_ids
        else (
            event.event_id in result.applied_event_ids
            and result.principal_cents == ledger.principal_cents
        )
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an idempotent transition event to an escrow ledger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        msg = f"Cannot apply unseen event {event.event_id!r} to CLOSED escrow ledger"
        raise ValueError(msg)
    handler = _ACTION_HANDLERS[event.action]
    return handler(ledger, event)
