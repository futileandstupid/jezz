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


def _apply_freeze(
    ledger: EscrowLedger,
    event: EscrowEvent,
) -> EscrowLedger:
    """Transition a FUNDED ledger to FROZEN when amount_cents is zero."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"FREEZE requires FUNDED state, got {ledger.state}"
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


def _apply_unfreeze(
    ledger: EscrowLedger,
    event: EscrowEvent,
) -> EscrowLedger:
    """Transition a FROZEN ledger back to FUNDED when amount_cents is zero."""
    if ledger.state != EscrowState.FROZEN:
        raise ValueError(
            f"UNFREEZE requires FROZEN state, got {ledger.state}"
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


def _apply_payout(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    """Apply a RELEASE or REFUND payout from a FUNDED ledger."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Payout {event.action} requires FUNDED state, got {ledger.state}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Payout amount {event.amount_cents} must be in 1..{ledger.held_cents}"
        )
    next_held = ledger.held_cents - event.amount_cents
    next_state = EscrowState.CLOSED if next_held == 0 else EscrowState.FUNDED
    next_released = ledger.released_cents + (
        event.amount_cents if is_release else 0
    )
    next_refunded = ledger.refunded_cents + (
        0 if is_release else event.amount_cents
    )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=next_held,
        released_cents=next_released,
        refunded_cents=next_refunded,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_release(
    ledger: EscrowLedger,
    event: EscrowEvent,
) -> EscrowLedger:
    """Apply a RELEASE payout event."""
    return _apply_payout(ledger, event, is_release=True)


def _apply_refund(
    ledger: EscrowLedger,
    event: EscrowEvent,
) -> EscrowLedger:
    """Apply a REFUND payout event."""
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
        and result.released_cents == 0
        and result.refunded_cents == 0
        and result.state == EscrowState.FUNDED
        and result.applied_event_ids == ()
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Open a new FUNDED escrow ledger with the given principal."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
    )


@icontract.ensure(
    lambda ledger, result: (
        result.principal_cents == ledger.principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents
        == result.principal_cents
        and (result.state == EscrowState.CLOSED) == (result.held_cents == 0)
    )
)
@jezz_callable
def apply_escrow_event(
    ledger: EscrowLedger,
    event: EscrowEvent,
) -> EscrowLedger:
    """Apply an escrow event idempotently to produce the next ledger state."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError("Cannot apply unseen event to a CLOSED escrow ledger")
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action}")
    return handler(ledger, event)
