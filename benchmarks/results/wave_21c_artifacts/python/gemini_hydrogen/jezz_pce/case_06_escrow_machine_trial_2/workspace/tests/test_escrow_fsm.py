"""Falsification tests for the escrow milestone state machine."""

from hypothesis import given, strategies as st
import icontract
import pytest

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def _check_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Verify principal conservation and closed-state equivalence."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _build_next_valid_event(
    data: st.DataObject, ledger: EscrowLedger, event_id: str
) -> EscrowEvent:
    """Draw a valid next event for the current ledger state."""
    if ledger.state == EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action == ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


def _assert_rejects_event(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises a domain or contract error."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        apply_escrow_event(ledger, event)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed invariant."""
    principal = data.draw(st.integers(min_value=1, max_value=1_000_000))
    ledger = open_escrow(principal)
    _check_ledger_invariants(ledger, principal)
    step_count = data.draw(st.integers(min_value=1, max_value=20))
    events: list[EscrowEvent] = []
    for idx in range(step_count):
        if ledger.state == EscrowState.CLOSED:
            break
        event = _build_next_valid_event(data, ledger, f"evt-{idx}")
        ledger = apply_escrow_event(ledger, event)
        _check_ledger_invariants(ledger, principal)
        events.append(event)
    replayed = replay_escrow_batch(principal, tuple(events))
    _check_ledger_invariants(replayed, principal)
    assert replayed == ledger


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid payouts/amounts raise."""
    principal = data.draw(st.integers(min_value=2, max_value=100_000))
    release_amt = data.draw(st.integers(min_value=1, max_value=principal - 1))
    funded = open_escrow(principal)
    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=release_amt)
    after_e1 = apply_escrow_event(funded, e1)
    assert apply_escrow_event(after_e1, e1) == after_e1
    dup_diff = EscrowEvent(event_id="e1", action=ActionKind.REFUND, amount_cents=1)
    assert apply_escrow_event(after_e1, dup_diff) == after_e1
    e2 = EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(after_e1, e2)
    assert apply_escrow_event(frozen, e1) == frozen
    assert apply_escrow_event(frozen, e2) == frozen
    _assert_rejects_event(frozen, EscrowEvent(event_id="unseen-rel", action=ActionKind.RELEASE, amount_cents=1))
    _assert_rejects_event(frozen, EscrowEvent(event_id="unseen-ref", action=ActionKind.REFUND, amount_cents=1))
    _assert_rejects_event(after_e1, EscrowEvent(event_id="zero-rel", action=ActionKind.RELEASE, amount_cents=0))
    _assert_rejects_event(after_e1, EscrowEvent(event_id="over-rel", action=ActionKind.RELEASE, amount_cents=after_e1.held_cents + 1))
    _assert_rejects_event(after_e1, EscrowEvent(event_id="nonzero-frz", action=ActionKind.FREEZE, amount_cents=1))
    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0))
    closed = apply_escrow_event(unfrozen, EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents))
    assert apply_escrow_event(closed, e1) == closed
    _assert_rejects_event(closed, EscrowEvent(event_id="unseen-closed", action=ActionKind.RELEASE, amount_cents=1))


def test_open_escrow_rejects_non_positive() -> None:
    """Opening an escrow with non-positive principal must raise."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        open_escrow(0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        open_escrow(-5)
