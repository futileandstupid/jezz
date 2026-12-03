"""Falsification and unit tests for the escrow milestone FSM."""

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError, IdentifierStr, PositiveInt
import pytest

from escrow_fsm.contracts import (
    ActionKind,
    EscrowEvent,
    EscrowLedger,
    EscrowState,
)
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

_ERROR_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(
    ledger: EscrowLedger,
    expected_principal: PositiveInt,
) -> None:
    assert ledger.principal_cents == expected_principal
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == ledger.principal_cents
    assert (ledger.state is EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_event_error(ledger: EscrowLedger, event: EscrowEvent) -> None:
    with pytest.raises(_ERROR_TYPES):
        apply_escrow_event(ledger, event)


def _draw_valid_event(
    data: st.DataObject,
    ledger: EscrowLedger,
    step_idx: int,
) -> EscrowEvent:
    event_id: IdentifierStr = f"evt-{step_idx}"
    if ledger.state is EscrowState.CLOSED:
        replay_id = data.draw(st.sampled_from(ledger.applied_event_ids))
        return EscrowEvent(event_id=replay_id, action=ActionKind.RELEASE, amount_cents=1)
    if ledger.state is EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    choice = data.draw(st.sampled_from(["release", "refund", "freeze"]))
    if choice == "freeze":
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    action = ActionKind.RELEASE if choice == "release" else ActionKind.REFUND
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """Verify principal conservation and closed-state invariant across reachable states."""
    principal = data.draw(st.integers(min_value=1, max_value=100_000))
    ledger = open_escrow(principal)
    _assert_ledger_invariants(ledger, principal)
    n_steps = data.draw(st.integers(min_value=1, max_value=20))
    events: list[EscrowEvent] = []
    for idx in range(n_steps):
        event = _draw_valid_event(data, ledger, idx)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal)
    replayed = replay_escrow_batch(principal, tuple(events))
    _assert_ledger_invariants(replayed, principal)
    assert replayed == ledger


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """Verify duplicate event_id idempotency in every state and invalid transition errors."""
    principal = data.draw(st.integers(min_value=10, max_value=50_000))
    first_amt = data.draw(st.integers(min_value=1, max_value=principal - 1))
    ledger = open_escrow(principal)
    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=first_amt)
    funded = apply_escrow_event(ledger, e1)
    dup_funded = EscrowEvent(event_id="e1", action=ActionKind.REFUND, amount_cents=1)
    assert apply_escrow_event(funded, dup_funded) == funded
    _expect_event_error(funded, EscrowEvent(event_id="bad-zero", action=ActionKind.RELEASE, amount_cents=0))
    _expect_event_error(
        funded,
        EscrowEvent(event_id="bad-over", action=ActionKind.REFUND, amount_cents=funded.held_cents + 1),
    )
    _expect_event_error(funded, EscrowEvent(event_id="bad-frz", action=ActionKind.FREEZE, amount_cents=1))
    _expect_event_error(funded, EscrowEvent(event_id="bad-unfrz", action=ActionKind.UNFREEZE, amount_cents=0))
    frozen = apply_escrow_event(funded, EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0))
    assert apply_escrow_event(frozen, EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=1)) == frozen
    _expect_event_error(frozen, EscrowEvent(event_id="f-rel", action=ActionKind.RELEASE, amount_cents=1))
    _expect_event_error(frozen, EscrowEvent(event_id="f-ref", action=ActionKind.REFUND, amount_cents=1))
    _expect_event_error(frozen, EscrowEvent(event_id="f-frz", action=ActionKind.FREEZE, amount_cents=0))
    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0))
    closed = apply_escrow_event(
        unfrozen,
        EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents),
    )
    assert closed.state is EscrowState.CLOSED
    assert apply_escrow_event(closed, EscrowEvent(event_id="e4", action=ActionKind.FREEZE, amount_cents=0)) == closed
    _expect_event_error(closed, EscrowEvent(event_id="c-new", action=ActionKind.RELEASE, amount_cents=1))


def test_open_escrow_invalid_principal() -> None:
    """Verify non-positive principal_cents is rejected when opening an escrow."""
    with pytest.raises(_ERROR_TYPES):
        open_escrow(0)
    with pytest.raises(_ERROR_TYPES):
        open_escrow(-100)


def test_replay_escrow_batch_with_duplicates() -> None:
    """Verify batch replay handles duplicate IDs and closes when held reaches zero."""
    events = (
        EscrowEvent(event_id="ev1", action=ActionKind.RELEASE, amount_cents=40),
        EscrowEvent(event_id="ev1", action=ActionKind.RELEASE, amount_cents=40),
        EscrowEvent(event_id="ev2", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="ev3", action=ActionKind.UNFREEZE, amount_cents=0),
        EscrowEvent(event_id="ev4", action=ActionKind.REFUND, amount_cents=60),
        EscrowEvent(event_id="ev4", action=ActionKind.REFUND, amount_cents=60),
    )
    result = replay_escrow_batch(100, events)
    _assert_ledger_invariants(result, 100)
    assert result.state is EscrowState.CLOSED
    assert result.released_cents == 40
    assert result.refunded_cents == 60
    assert result.applied_event_ids == ("ev1", "ev2", "ev3", "ev4")
