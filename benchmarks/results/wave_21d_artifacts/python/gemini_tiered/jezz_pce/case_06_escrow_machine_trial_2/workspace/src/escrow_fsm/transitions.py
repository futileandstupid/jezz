"""State transition functions for the escrow milestone state machine."""

import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState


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
    """Initialize a new funded escrow ledger with the given principal."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_freeze_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    expected_state: EscrowState,
    next_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN when amount_cents is zero."""
    if ledger.state != expected_state:
        msg = f"{event.action} requires state {expected_state!r}, got {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents != 0:
        msg = f"{event.action} requires amount_cents == 0, got {event.amount_cents}"
        raise ValueError(msg)
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_payout(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a RELEASE or REFUND payout from a FUNDED escrow ledger."""
    if ledger.state != EscrowState.FUNDED:
        msg = f"{event.action} requires state {EscrowState.FUNDED!r}, got {ledger.state!r}"
        raise ValueError(msg)
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = (
            f"{event.action} requires 1 <= amount_cents <= {ledger.held_cents}, "
            f"got {event.amount_cents}"
        )
        raise ValueError(msg)
    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + (
        event.amount_cents if event.action == ActionKind.RELEASE else 0
    )
    new_refunded = ledger.refunded_cents + (
        event.amount_cents if event.action == ActionKind.REFUND else 0
    )
    next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=next_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


@icontract.ensure(
    lambda result, ledger: (
        result.principal_cents == ledger.principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents
        == ledger.principal_cents
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a single escrow event idempotently, enforcing state and amount rules."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        msg = f"Cannot apply unseen event {event.event_id!r} to CLOSED ledger"
        raise ValueError(msg)
    if event.action == ActionKind.FREEZE:
        return _apply_freeze_toggle(
            ledger,
            event,
            expected_state=EscrowState.FUNDED,
            next_state=EscrowState.FROZEN,
        )
    if event.action == ActionKind.UNFREEZE:
        return _apply_freeze_toggle(
            ledger,
            event,
            expected_state=EscrowState.FROZEN,
            next_state=EscrowState.FUNDED,
        )
    return _apply_payout(ledger, event)
