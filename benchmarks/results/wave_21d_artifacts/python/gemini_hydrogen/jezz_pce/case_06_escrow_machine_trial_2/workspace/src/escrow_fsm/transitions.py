from collections.abc import Callable
from types import MappingProxyType
from typing import Final

import icontract

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from jezz.guards import PositiveInt, jezz_callable

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def _toggle_freeze(
    ledger: EscrowLedger,
    event: EscrowEvent,
    expected_state: EscrowState,
    target_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN when amount_cents is zero."""
    if ledger.state != expected_state:
        raise ValueError(
            f"{event.action.value.upper()} requires {expected_state.value} state, "
            f"got {ledger.state!r}"
        )
    if event.amount_cents != 0:
        raise ValueError(
            f"{event.action.value.upper()} requires amount_cents == 0, "
            f"got {event.amount_cents}"
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=target_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Freeze a FUNDED escrow ledger."""
    return _toggle_freeze(ledger, event, EscrowState.FUNDED, EscrowState.FROZEN)


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Unfreeze a FROZEN escrow ledger."""
    return _toggle_freeze(ledger, event, EscrowState.FROZEN, EscrowState.FUNDED)


def _apply_payout(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    """Apply a RELEASE or REFUND payout on a FUNDED ledger."""
    if ledger.state != EscrowState.FUNDED:
        raise ValueError(
            f"{event.action.value.upper()} requires FUNDED state, got {ledger.state!r}"
        )
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"Payout amount_cents ({event.amount_cents}) must be in 1..{ledger.held_cents}"
        )
    new_held = ledger.held_cents - event.amount_cents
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


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release funds from a FUNDED escrow ledger."""
    return _apply_payout(ledger, event, is_release=True)


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund funds from a FUNDED escrow ledger."""
    return _apply_payout(ledger, event, is_release=False)


_ACTION_HANDLERS: Final[MappingProxyType[ActionKind, _TransitionHandler]] = (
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
    lambda principal_cents, result: (
        result.principal_cents == principal_cents
        and result.held_cents == principal_cents
        and result.released_cents == 0
        and result.refunded_cents == 0
        and result.state == EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Create an initial FUNDED escrow ledger with all principal held."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
    )


@icontract.ensure(
    lambda ledger, result: result.principal_cents == ledger.principal_cents
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently, enforcing state and amount invariants."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        raise ValueError(
            f"Cannot apply unseen event {event.event_id!r} to a CLOSED ledger"
        )
    handler = _ACTION_HANDLERS[event.action]
    return handler(ledger, event)
