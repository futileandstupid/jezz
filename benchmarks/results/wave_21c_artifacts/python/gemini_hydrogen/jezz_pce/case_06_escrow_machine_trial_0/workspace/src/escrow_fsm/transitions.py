"""State transition logic for the escrow milestone state machine."""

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


def _next_state_for_held(held_cents: int) -> EscrowState:
    if held_cents == 0:
        return EscrowState.CLOSED
    return EscrowState.FUNDED


def _validate_funded_payout(ledger: EscrowLedger, event: EscrowEvent) -> int:
    if ledger.state is not EscrowState.FUNDED:
        raise ValueError(f"Cannot {event.action} from state {ledger.state}")
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action} amount {event.amount_cents} out of range [1, {ledger.held_cents}]"
        )
    return ledger.held_cents - event.amount_cents


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    new_held = _validate_funded_payout(ledger, event)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents + event.amount_cents,
        refunded_cents=ledger.refunded_cents,
        state=_next_state_for_held(new_held),
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    new_held = _validate_funded_payout(ledger, event)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents + event.amount_cents,
        state=_next_state_for_held(new_held),
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if ledger.state is not EscrowState.FUNDED:
        raise ValueError(f"Cannot freeze from state {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError(f"Freeze requires amount_cents == 0, got {event.amount_cents}")
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if ledger.state is not EscrowState.FROZEN:
        raise ValueError(f"Cannot unfreeze from state {ledger.state}")
    if event.amount_cents != 0:
        raise ValueError(f"Unfreeze requires amount_cents == 0, got {event.amount_cents}")
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = MappingProxyType({
    ActionKind.RELEASE: _apply_release,
    ActionKind.REFUND: _apply_refund,
    ActionKind.FREEZE: _apply_freeze,
    ActionKind.UNFREEZE: _apply_unfreeze,
})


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
    """Create a newly funded escrow ledger for the given principal."""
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
        == result.principal_cents
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an idempotent escrow event to the ledger and return the next snapshot."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state is EscrowState.CLOSED:
        raise ValueError(
            f"Escrow is closed; cannot apply unseen event {event.event_id!r}"
        )
    handler = _ACTION_HANDLERS[event.action]
    return handler(ledger, event)
