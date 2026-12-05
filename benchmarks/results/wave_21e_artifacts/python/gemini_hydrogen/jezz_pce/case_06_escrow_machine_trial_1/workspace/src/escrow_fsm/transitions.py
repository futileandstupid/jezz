"""Pure state-transition functions for the idempotent escrow milestone FSM."""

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
    """Transition a FUNDED escrow ledger to FROZEN when amount_cents is zero."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"FREEZE requires FUNDED state, got {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError(f"FREEZE requires amount_cents == 0, got {event.amount_cents}")
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN escrow ledger to FUNDED when amount_cents is zero."""
    if ledger.state != EscrowState.FROZEN:
        raise ValueError(f"UNFREEZE requires FROZEN state, got {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError(f"UNFREEZE requires amount_cents == 0, got {event.amount_cents}")
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply RELEASE or REFUND payout on a FUNDED ledger and close if held reaches zero."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"{event.action} requires FUNDED state, got {ledger.state}")
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action} requires 1 <= amount_cents <= {ledger.held_cents}, "
            f"got {event.amount_cents}"
        )
    new_held = ledger.held_cents - event.amount_cents
    is_release = event.action == ActionKind.RELEASE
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


type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = (
    MappingProxyType({
        ActionKind.FREEZE: _apply_freeze,
        ActionKind.UNFREEZE: _apply_unfreeze,
        ActionKind.RELEASE: _apply_payout,
        ActionKind.REFUND: _apply_payout,
    })
)


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.released_cents == 0
        and result.refunded_cents == 0
        and result.state == EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger holding the full principal."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


@icontract.ensure(
    lambda result, ledger: (
        result.principal_cents == ledger.principal_cents
        and (
            result == ledger
            or len(result.applied_event_ids) == len(ledger.applied_event_ids) + 1
        )
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently, enforcing state and balance invariants."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(f"CLOSED escrow rejects unseen event {event.event_id!r}")
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action}")
    return handler(ledger, event)
