"""Falsification tests for escrow milestone state machine invariants."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from escrow_fsm.contracts import (
    ActionKind,
    EscrowEvent,
    EscrowLedger,
    EscrowState,
)
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(
    ledger: EscrowLedger,
    expected_principal: int,
) -> None:
    """Verify principal conservation and closure-depletion equivalence."""
    assert ledger.principal_cents == expected_principal
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == expected_principal
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_transition_error(
    ledger: EscrowLedger,
    event: EscrowEvent,
) -> None:
    """Assert that applying an invalid event raises a domain or contract error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _append_next_valid_event(
    data: st.DataObject,
    ledger: EscrowLedger,
    step_idx: int,
    events: list[EscrowEvent],
) -> None:
    """Draw and append a valid or duplicate event for the current ledger state."""
    if len(ledger.applied_event_ids) > 0 and data.draw(st.booleans()):
        dup_id = data.draw(st.sampled_from(ledger.applied_event_ids))
        dup_action = data.draw(st.sampled_from(tuple(ActionKind)))
        dup_amt = data.draw(st.integers(min_value=0, max_value=100))
        events.append(EscrowEvent(event_id=dup_id, action=dup_action, amount_cents=dup_amt))
        return
    event_id = f"evt-{step_idx}"
    if ledger.state == EscrowState.FROZEN:
        events.append(EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0))
        return
    if ledger.state == EscrowState.CLOSED:
        return
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action == ActionKind.FREEZE:
        events.append(EscrowEvent(event_id=event_id, action=action, amount_cents=0))
        return
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    events.append(EscrowEvent(event_id=event_id, action=action, amount_cents=amount))


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable ledger conserves principal and closure equivalence."""
    principal = data.draw(st.integers(min_value=1, max_value=100_000))
    ledger = open_escrow(principal)
    _assert_ledger_invariants(ledger, principal)
    n_steps = data.draw(st.integers(min_value=1, max_value=20))
    events: list[EscrowEvent] = []
    for idx in range(n_steps):
        before_len = len(events)
        _append_next_valid_event(data, ledger, idx, events)
        if len(events) > before_len:
            ledger = apply_escrow_event(ledger, events[-1])
            _assert_ledger_invariants(ledger, principal)
    replayed = replay_escrow_batch(principal, tuple(events))
    assert replayed == ledger
    _assert_ledger_invariants(replayed, principal)


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are no-ops; invalid payouts or amounts raise."""
    principal = data.draw(st.integers(min_value=2, max_value=50_000))
    partial = data.draw(st.integers(min_value=1, max_value=principal - 1))
    ev_rel = EscrowEvent(event_id="rel-1", action=ActionKind.RELEASE, amount_cents=partial)
    ledger_funded = apply_escrow_event(open_escrow(principal), ev_rel)
    ev_dup_funded = EscrowEvent(event_id="rel-1", action=ActionKind.FREEZE, amount_cents=0)
    assert apply_escrow_event(ledger_funded, ev_dup_funded) == ledger_funded

    ev_freeze = EscrowEvent(event_id="frz-1", action=ActionKind.FREEZE, amount_cents=0)
    ledger_frozen = apply_escrow_event(ledger_funded, ev_freeze)
    assert apply_escrow_event(ledger_frozen, ev_rel) == ledger_frozen
    assert apply_escrow_event(ledger_frozen, ev_freeze) == ledger_frozen
    _expect_transition_error(
        ledger_frozen,
        EscrowEvent(event_id="unseen-rel", action=ActionKind.RELEASE, amount_cents=1),
    )
    _expect_transition_error(
        ledger_frozen,
        EscrowEvent(event_id="unseen-ref", action=ActionKind.REFUND, amount_cents=1),
    )

    ev_unfreeze = EscrowEvent(event_id="ufz-1", action=ActionKind.UNFREEZE, amount_cents=0)
    ledger_unfrozen = apply_escrow_event(ledger_frozen, ev_unfreeze)
    assert apply_escrow_event(ledger_unfrozen, ev_unfreeze) == ledger_unfrozen

    remaining = ledger_unfrozen.held_cents
    ev_close = EscrowEvent(event_id="ref-close", action=ActionKind.REFUND, amount_cents=remaining)
    ledger_closed = apply_escrow_event(ledger_unfrozen, ev_close)
    assert ledger_closed.state == EscrowState.CLOSED
    assert apply_escrow_event(ledger_closed, ev_rel) == ledger_closed
    assert apply_escrow_event(ledger_closed, ev_close) == ledger_closed
    _expect_transition_error(
        ledger_closed,
        EscrowEvent(event_id="unseen-closed", action=ActionKind.FREEZE, amount_cents=0),
    )


def test_invalid_amounts_and_open_escrow_bounds() -> None:
    """Reject non-positive principal, zero/overdraft payouts, and non-zero freeze amounts."""
    with pytest.raises(_EXPECTED_ERRORS):
        open_escrow(0)
    ledger = open_escrow(100)
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="zero-rel", action=ActionKind.RELEASE, amount_cents=0),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="over-ref", action=ActionKind.REFUND, amount_cents=101),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="bad-frz", action=ActionKind.FREEZE, amount_cents=1),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="bad-ufz", action=ActionKind.UNFREEZE, amount_cents=0),
    )
