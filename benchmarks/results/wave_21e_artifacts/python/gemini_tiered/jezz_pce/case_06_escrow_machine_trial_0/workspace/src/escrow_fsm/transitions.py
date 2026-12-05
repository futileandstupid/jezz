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

type _TransitionFn = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.released_cents == 0
        and result.refunded_cents == 0
        and result.state is EscrowState.FUNDED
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
        applied_event_ids=(),
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a funded escrow to frozen when amount is zero."""
    if ledger.state is not EscrowState.FUNDED:
        msg = f"Cannot freeze escrow in state {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents != 0:
        msg = f"Freeze requires amount_cents == 0, got {event.amount_cents}"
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
    """Transition a frozen escrow back to funded when amount is zero."""
    if ledger.state is not EscrowState.FROZEN:
        msg = f"Cannot unfreeze escrow in state {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents != 0:
        msg = f"Unfreeze requires amount_cents == 0, got {event.amount_cents}"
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
    """Release or refund held funds from a funded escrow."""
    if ledger.state is not EscrowState.FUNDED:
        msg = f"Cannot {event.action.value} funds in state {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = (
            f"Invalid {event.action.value} amount {event.amount_cents}; "
            f"must be between 1 and {ledger.held_cents}"
        )
        raise ValueError(msg)
    new_held = ledger.held_cents - event.amount_cents
    is_release = event.action is ActionKind.RELEASE
    new_released = ledger.released_cents + (event.amount_cents if is_release else 0)
    new_refunded = ledger.refunded_cents + (0 if is_release else event.amount_cents)
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionFn]] = MappingProxyType(
    {
        ActionKind.FREEZE: _apply_freeze,
        ActionKind.UNFREEZE: _apply_unfreeze,
        ActionKind.RELEASE: _apply_payout,
        ActionKind.REFUND: _apply_payout,
    }
)


@icontract.ensure(
    lambda result, ledger: (
        result.principal_cents == ledger.principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents
        == result.principal_cents
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently to the ledger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state is EscrowState.CLOSED:
        msg = f"Escrow is closed; cannot apply unseen event {event.event_id!r}"
        raise ValueError(msg)
    handler = _ACTION_HANDLERS[event.action]
    return handler(ledger, event)
