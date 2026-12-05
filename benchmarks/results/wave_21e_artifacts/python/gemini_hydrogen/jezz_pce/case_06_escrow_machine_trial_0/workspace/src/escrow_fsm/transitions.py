from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.state == EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Create a new funded escrow ledger with the given principal in cents."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    required_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    if ledger.state != required_state:
        raise ValueError(
            f"Action {event.action} requires state {required_state}, got {ledger.state}"
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"Action {event.action} requires amount_cents == 0, got {event.amount_cents}"
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=target_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"Payout action {event.action} requires state {EscrowState.FUNDED}, got {ledger.state}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Payout amount_cents={event.amount_cents} out of range [1, {ledger.held_cents}]"
        )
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


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_toggle(
        ledger,
        event,
        required_state=EscrowState.FUNDED,
        target_state=EscrowState.FROZEN,
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_toggle(
        ledger,
        event,
        required_state=EscrowState.FROZEN,
        target_state=EscrowState.FUNDED,
    )


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = MappingProxyType(
    {
        ActionKind.FREEZE: _handle_freeze,
        ActionKind.UNFREEZE: _handle_unfreeze,
        ActionKind.RELEASE: _apply_payout,
        ActionKind.REFUND: _apply_payout,
    }
)


@icontract.ensure(
    lambda result, ledger: (
        result.principal_cents == ledger.principal_cents
        and result.held_cents <= ledger.held_cents
        and result.released_cents >= ledger.released_cents
        and result.refunded_cents >= ledger.refunded_cents
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an idempotent transition event to an escrow ledger."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Closed escrow rejects unseen event {event.event_id!r}"
        )
    handler = _ACTION_HANDLERS.get(event.action)
    if handler is None:
        raise ValueError(f"Unsupported escrow action: {event.action!r}")
    return handler(ledger, event)
