from __future__ import annotations

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Verify principal conservation and closed-state zero-held invariants."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _build_valid_step_event(
    data: st.DataObject,
    ledger: EscrowLedger,
    step_idx: int,
) -> EscrowEvent:
    """Generate a valid EscrowEvent for the current non-closed ledger state."""
    event_id = f"evt-{step_idx}"
    if ledger.state == EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action == ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


def _assert_rejects_unseen(
    ledger: EscrowLedger,
    event: EscrowEvent,
) -> None:
    """Assert that applying an invalid unseen event raises a contract or value error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed-state invariant."""
    principal = data.draw(st.integers(min_value=1, max_value=50_000))
    ledger = open_escrow(principal)
    _assert_ledger_invariants(ledger, principal)
    assert ledger.state.value == "funded"

    num_steps = data.draw(st.integers(min_value=0, max_value=20))
    events: list[EscrowEvent] = []
    for step_idx in range(num_steps):
        if ledger.state == EscrowState.CLOSED:
            break
        event = _build_valid_step_event(data, ledger, step_idx)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal)

    replayed = replay_escrow_batch(principal, tuple(events))
    assert replayed == ledger
    _assert_ledger_invariants(replayed, principal)


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent in any state; invalid transitions raise."""
    principal = data.draw(st.integers(min_value=2, max_value=20_000))
    ledger = open_escrow(principal)
    num_steps = data.draw(st.integers(min_value=1, max_value=10))
    events: list[EscrowEvent] = []
    for step_idx in range(num_steps):
        if ledger.state == EscrowState.CLOSED:
            break
        event = _build_valid_step_event(data, ledger, step_idx)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)

    dup_id = data.draw(st.sampled_from(ledger.applied_event_ids))
    dup_action = data.draw(st.sampled_from(tuple(ActionKind)))
    dup_amount = data.draw(st.integers(min_value=0, max_value=principal))
    dup_event = EscrowEvent(event_id=dup_id, action=dup_action, amount_cents=dup_amount)
    assert apply_escrow_event(ledger, dup_event) == ledger

    batch_with_dup = (*events, dup_event)
    assert replay_escrow_batch(principal, batch_with_dup) == ledger


def test_escrow_invalid_amounts_and_states_raise() -> None:
    """Verify invalid principal, ledger invariants, payouts when FROZEN/CLOSED, and bad amounts raise."""
    with pytest.raises(_EXPECTED_ERRORS):
        open_escrow(0)
    with pytest.raises(_EXPECTED_ERRORS):
        EscrowLedger(
            principal_cents=100,
            held_cents=50,
            released_cents=40,
            refunded_cents=0,
            state=EscrowState.FUNDED,
        )

    funded = open_escrow(100)
    _assert_rejects_unseen(funded, EscrowEvent(event_id="r0", action=ActionKind.RELEASE, amount_cents=0))
    _assert_rejects_unseen(funded, EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=101))
    _assert_rejects_unseen(funded, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0))
    _assert_rejects_unseen(funded, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=1))

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="frz", action=ActionKind.FREEZE, amount_cents=0))
    _assert_rejects_unseen(frozen, EscrowEvent(event_id="rel", action=ActionKind.RELEASE, amount_cents=10))
    _assert_rejects_unseen(frozen, EscrowEvent(event_id="ref", action=ActionKind.REFUND, amount_cents=10))
    _assert_rejects_unseen(frozen, EscrowEvent(event_id="frz2", action=ActionKind.FREEZE, amount_cents=0))
    assert apply_escrow_event(frozen, EscrowEvent(event_id="frz", action=ActionKind.RELEASE, amount_cents=50)) == frozen

    closed = apply_escrow_event(funded, EscrowEvent(event_id="all", action=ActionKind.RELEASE, amount_cents=100))
    assert closed.state.value == "closed"
    _assert_rejects_unseen(closed, EscrowEvent(event_id="unseen", action=ActionKind.UNFREEZE, amount_cents=0))
    assert apply_escrow_event(closed, EscrowEvent(event_id="all", action=ActionKind.FREEZE, amount_cents=0)) == closed
