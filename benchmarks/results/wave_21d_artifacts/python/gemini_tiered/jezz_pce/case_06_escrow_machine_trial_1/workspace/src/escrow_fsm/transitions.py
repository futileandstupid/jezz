"""State transition functions for the escrow milestone finite state machine."""

from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def _apply_freeze_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    required_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    """Apply a zero-amount freeze or unfreeze transition between FUNDED and FROZEN."""
    if ledger.state is not required_state:
        msg = (
            f"Action {event.action.value!r} requires state {required_state.value!r}, "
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
        state=target_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED escrow ledger to FROZEN."""
    return _apply_freeze_toggle(
        ledger,
        event,
        required_state=EscrowState.FUNDED,
        target_state=EscrowState.FROZEN,
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN escrow ledger back to FUNDED."""
    return _apply_freeze_toggle(
        ledger,
        event,
        required_state=EscrowState.FROZEN,
        target_state=EscrowState.FUNDED,
    )


def _apply_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a RELEASE or REFUND payout event on a FUNDED escrow ledger."""
    if ledger.state is not EscrowState.FUNDED:
        msg = (
            f"Action {event.action.value!r} requires state {EscrowState.FUNDED.value!r}, "
            f"got {ledger.state.value!r}"
        )
        raise ValueError(msg)
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = (
            f"Payout amount_cents={event.amount_cents} out of range [1, {ledger.held_cents}]"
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


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = MappingProxyType({
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _apply_payout,
    ActionKind.REFUND: _apply_payout,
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
    """Initialize a new FUNDED escrow ledger with the given positive principal."""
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
        and (result.held_cents + result.released_cents + result.refunded_cents)
        == ledger.principal_cents
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently, enforcing state and amount invariants."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state is EscrowState.CLOSED:
        msg = f"Escrow is closed; cannot apply unseen event {event.event_id!r}"
        raise ValueError(msg)
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        msg = f"Unsupported escrow action: {event.action!r}"
        raise ValueError(msg)
    return handler(ledger, event)
