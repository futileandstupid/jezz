"""State transition functions for the escrow milestone finite state machine."""

from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from jezz.guards import PositiveInt, jezz_callable

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def _apply_state_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    expected_state: EscrowState,
    next_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN when amount_cents is zero."""
    if ledger.state != expected_state:
        msg = (
            f"Action {event.action.value!r} requires state {expected_state.value!r}, "
            f"got {ledger.state.value!r}"
        )
        raise ValueError(msg)
    if event.amount_cents != 0:
        msg = f"Action {event.action.value!r} requires amount_cents == 0, got {event.amount_cents}"
        raise ValueError(msg)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_refund: bool,
) -> EscrowLedger:
    """Apply a RELEASE or REFUND payout from a FUNDED ledger."""
    if ledger.state != EscrowState.FUNDED:
        msg = (
            f"Action {event.action.value!r} requires state {EscrowState.FUNDED.value!r}, "
            f"got {ledger.state.value!r}"
        )
        raise ValueError(msg)
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = (
            f"Action {event.action.value!r} requires 1 <= amount_cents <= {ledger.held_cents}, "
            f"got {event.amount_cents}"
        )
        raise ValueError(msg)
    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + (0 if is_refund else event.amount_cents)
    new_refunded = ledger.refunded_cents + (event.amount_cents if is_refund else 0)
    next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Freeze a FUNDED escrow ledger."""
    return _apply_state_toggle(
        ledger,
        event,
        expected_state=EscrowState.FUNDED,
        next_state=EscrowState.FROZEN,
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Unfreeze a FROZEN escrow ledger."""
    return _apply_state_toggle(
        ledger,
        event,
        expected_state=EscrowState.FROZEN,
        next_state=EscrowState.FUNDED,
    )


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release funds from a FUNDED escrow ledger."""
    return _apply_payout(ledger, event, is_refund=False)


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund funds from a FUNDED escrow ledger."""
    return _apply_payout(ledger, event, is_refund=True)


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = MappingProxyType(
    {
        ActionKind.FREEZE: _apply_freeze,
        ActionKind.UNFREEZE: _apply_unfreeze,
        ActionKind.RELEASE: _apply_release,
        ActionKind.REFUND: _apply_refund,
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
    """Open a new FUNDED escrow ledger with the given principal in cents."""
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
        and (result.state == EscrowState.CLOSED) == (result.held_cents == 0)
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a single escrow event idempotently, enforcing FSM transition rules."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        msg = f"Cannot apply unseen event {event.event_id!r} to CLOSED escrow ledger"
        raise ValueError(msg)
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        msg = f"Unsupported escrow action: {event.action!r}"
        raise ValueError(msg)
    return handler(ledger, event)
