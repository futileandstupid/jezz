"""State transition functions for the escrow milestone finite state machine."""

from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED escrow ledger to FROZEN when amount_cents is zero."""
    if ledger.state is not EscrowState.FUNDED:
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


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN escrow ledger back to FUNDED when amount_cents is zero."""
    if ledger.state is not EscrowState.FROZEN:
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


def _handle_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a RELEASE or REFUND payout from a FUNDED escrow ledger."""
    if ledger.state is not EscrowState.FUNDED:
        msg = f"{event.action.value.upper()} requires FUNDED state, got {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = (
            f"{event.action.value.upper()} requires 1 <= amount_cents <= {ledger.held_cents}, "
            f"got {event.amount_cents}"
        )
        raise ValueError(msg)
    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    is_release = event.action is ActionKind.RELEASE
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
] = MappingProxyType({
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_payout,
    ActionKind.REFUND: _handle_payout,
})


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.state is EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Create a new FUNDED escrow ledger with the given positive principal."""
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
        and result.held_cents + result.released_cents + result.refunded_cents
        == ledger.principal_cents
        and (result.state is EscrowState.CLOSED) == (result.held_cents == 0)
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently, enforcing state and amount invariants."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state is EscrowState.CLOSED:
        msg = f"Cannot apply unseen event {event.event_id!r} to CLOSED escrow ledger"
        raise ValueError(msg)
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        msg = f"Unsupported escrow action: {event.action!r}"
        raise ValueError(msg)
    return handler(ledger, event)
