"""Falsification tests for escrow milestone state machine invariants."""

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Verify principal conservation and closed-state biconditional on a ledger."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_transition_error(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises a domain or contract error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _draw_funded_event(data: st.DataObject, ledger: EscrowLedger, idx: int) -> EscrowEvent:
    """Draw a valid event for a FUNDED escrow ledger."""
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    event_id = f"evt-{idx}"
    if action == ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=action, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


def _draw_valid_event(data: st.DataObject, ledger: EscrowLedger, idx: int) -> EscrowEvent:
    """Draw a valid next event (or duplicate) for any reachable ledger state."""
    if ledger.state == EscrowState.CLOSED:
        dup_id = data.draw(st.sampled_from(ledger.applied_event_ids))
        return EscrowEvent(event_id=dup_id, action=ActionKind.RELEASE, amount_cents=1)
    if ledger.state == EscrowState.FROZEN:
        return EscrowEvent(event_id=f"evt-{idx}", action=ActionKind.UNFREEZE, amount_cents=0)
    return _draw_funded_event(data, ledger, idx)


@settings(max_examples=50)
@given(data=st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed invariants."""
    principal_cents = data.draw(st.integers(min_value=1, max_value=1_000_000))
    steps = data.draw(st.integers(min_value=1, max_value=20))
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    events: list[EscrowEvent] = []
    for idx in range(steps):
        event = _draw_valid_event(data, ledger, idx)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(events))
    _assert_ledger_invariants(replayed, principal_cents)
    assert replayed == ledger


@settings(max_examples=50)
@given(data=st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid states/amounts raise."""
    principal_cents = data.draw(st.integers(min_value=10, max_value=100_000))
    first_release = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    ledger = open_escrow(principal_cents)

    ev_rel = EscrowEvent(event_id="ev-rel", action=ActionKind.RELEASE, amount_cents=first_release)
    ledger = apply_escrow_event(ledger, ev_rel)
    dup_funded = EscrowEvent(event_id="ev-rel", action=ActionKind.REFUND, amount_cents=1)
    assert apply_escrow_event(ledger, dup_funded) == ledger

    _expect_transition_error(ledger, EscrowEvent(event_id="bad-zero", action=ActionKind.RELEASE, amount_cents=0))
    _expect_transition_error(ledger, EscrowEvent(event_id="bad-over", action=ActionKind.REFUND, amount_cents=ledger.held_cents + 1))
    _expect_transition_error(ledger, EscrowEvent(event_id="bad-frz", action=ActionKind.FREEZE, amount_cents=1))

    ev_freeze = EscrowEvent(event_id="ev-frz", action=ActionKind.FREEZE, amount_cents=0)
    ledger = apply_escrow_event(ledger, ev_freeze)
    assert apply_escrow_event(ledger, ev_rel) == ledger
    assert apply_escrow_event(ledger, ev_freeze) == ledger
    _expect_transition_error(ledger, EscrowEvent(event_id="frz-rel", action=ActionKind.RELEASE, amount_cents=1))
    _expect_transition_error(ledger, EscrowEvent(event_id="frz-ref", action=ActionKind.REFUND, amount_cents=1))
    _expect_transition_error(ledger, EscrowEvent(event_id="frz-unfrz-amt", action=ActionKind.UNFREEZE, amount_cents=1))

    ev_unfreeze = EscrowEvent(event_id="ev-unfrz", action=ActionKind.UNFREEZE, amount_cents=0)
    ledger = apply_escrow_event(ledger, ev_unfreeze)
    ev_close = EscrowEvent(event_id="ev-close", action=ActionKind.REFUND, amount_cents=ledger.held_cents)
    ledger = apply_escrow_event(ledger, ev_close)
    assert ledger.state == EscrowState.CLOSED
    assert apply_escrow_event(ledger, ev_rel) == ledger
    _expect_transition_error(ledger, EscrowEvent(event_id="closed-unseen", action=ActionKind.FREEZE, amount_cents=0))
    with pytest.raises(_EXPECTED_ERRORS):
        open_escrow(0)
