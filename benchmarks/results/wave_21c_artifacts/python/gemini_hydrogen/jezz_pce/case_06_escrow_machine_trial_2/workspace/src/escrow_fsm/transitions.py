"""State transition logic for the escrow milestone state machine."""

from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract

from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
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


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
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


def _validate_payout(ledger: EscrowLedger, event: EscrowEvent) -> None:
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(f"{event.action} requires FUNDED state, got {ledger.state}")
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action} amount {event.amount_cents} out of range [1, {ledger.held_cents}]"
        )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _validate_payout(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents + event.amount_cents,
        refunded_cents=ledger.refunded_cents,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    _validate_payout(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents + event.amount_cents,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_TRANSITION_HANDLERS: Final[MappingProxyType[ActionKind, TransitionHandler]] = (
    MappingProxyType(
        {
            ActionKind.FREEZE: _handle_freeze,
            ActionKind.UNFREEZE: _handle_unfreeze,
            ActionKind.RELEASE: _handle_release,
            ActionKind.REFUND: _handle_refund,
        }
    )
)


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: result.principal_cents == principal_cents
    and result.held_cents == principal_cents
    and result.released_cents == 0
    and result.refunded_cents == 0
    and result.state == EscrowState.FUNDED
    and result.applied_event_ids == ()
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Initialize a funded escrow ledger with the given positive principal."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


@icontract.ensure(lambda result, ledger: result.principal_cents == ledger.principal_cents)
@icontract.ensure(lambda result, event: event.event_id in result.applied_event_ids)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a single escrow event idempotently to the ledger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event {event.event_id!r} to a closed escrow"
        )
    handler = _TRANSITION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action}")
    return handler(ledger, event)
