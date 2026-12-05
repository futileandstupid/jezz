"""Falsification tests for escrow milestone state machine invariants."""

import icontract
import pytest
from hypothesis import given, strategies as st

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


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Verify principal conservation and closed-state alignment."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_transition_error(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Verify that applying an invalid event raises an expected error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed-state invariant."""
    principal_cents = data.draw(st.integers(min_value=1, max_value=1_000_000))
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    events: list[EscrowEvent] = []
    num_steps = data.draw(st.integers(min_value=0, max_value=25))
    for idx in range(num_steps):
        if ledger.state == EscrowState.CLOSED:
            break
        if ledger.state == EscrowState.FROZEN:
            event = EscrowEvent(
                event_id=f"evt-{idx}",
                action=ActionKind.UNFREEZE,
                amount_cents=0,
            )
        else:
            action = data.draw(
                st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
            )
            amount = (
                0
                if action == ActionKind.FREEZE
                else data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
            )
            event = EscrowEvent(event_id=f"evt-{idx}", action=action, amount_cents=amount)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(events))
    _assert_ledger_invariants(replayed, principal_cents)
    assert replayed == ledger


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid states/amounts raise."""
    principal_cents = data.draw(st.integers(min_value=20, max_value=100_000))
    first_release = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    ledger = open_escrow(principal_cents)
    e_rel = EscrowEvent(event_id="evt-rel", action=ActionKind.RELEASE, amount_cents=first_release)
    ledger = apply_escrow_event(ledger, e_rel)
    assert apply_escrow_event(ledger, e_rel) == ledger
    e_frz = EscrowEvent(event_id="evt-frz", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(ledger, e_frz)
    assert frozen.state == EscrowState.FROZEN
    assert apply_escrow_event(frozen, e_rel) == frozen
    assert apply_escrow_event(frozen, e_frz) == frozen
    _expect_transition_error(
        frozen,
        EscrowEvent(event_id="evt-bad-pay", action=ActionKind.RELEASE, amount_cents=1),
    )
    _expect_transition_error(
        frozen,
        EscrowEvent(event_id="evt-bad-ref", action=ActionKind.REFUND, amount_cents=1),
    )
    e_unfrz = EscrowEvent(event_id="evt-unfrz", action=ActionKind.UNFREEZE, amount_cents=0)
    unfrozen = apply_escrow_event(frozen, e_unfrz)
    e_close = EscrowEvent(
        event_id="evt-close",
        action=ActionKind.REFUND,
        amount_cents=unfrozen.held_cents,
    )
    closed = apply_escrow_event(unfrozen, e_close)
    assert closed.state == EscrowState.CLOSED
    assert apply_escrow_event(closed, e_close) == closed
    _expect_transition_error(
        closed,
        EscrowEvent(event_id="evt-unseen", action=ActionKind.FREEZE, amount_cents=0),
    )
    batch = (e_rel, e_rel, e_frz, e_frz, e_unfrz, e_close, e_close)
    assert replay_escrow_batch(principal_cents, batch) == closed


def test_invalid_amounts_and_states_raise() -> None:
    """Verify invalid open_escrow, zero/over-held payouts, and non-zero freeze amounts raise."""
    with pytest.raises(_EXPECTED_ERRORS):
        open_escrow(0)
    ledger = open_escrow(100)
    _expect_transition_error(
        ledger, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=0)
    )
    _expect_transition_error(
        ledger, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=101)
    )
    _expect_transition_error(
        ledger, EscrowEvent(event_id="e3", action=ActionKind.FREEZE, amount_cents=1)
    )
    _expect_transition_error(
        ledger, EscrowEvent(event_id="e4", action=ActionKind.UNFREEZE, amount_cents=0)
    )
    frozen = apply_escrow_event(
        ledger, EscrowEvent(event_id="e5", action=ActionKind.FREEZE, amount_cents=0)
    )
    _expect_transition_error(
        frozen, EscrowEvent(event_id="e6", action=ActionKind.UNFREEZE, amount_cents=1)
    )
    _expect_transition_error(
        frozen, EscrowEvent(event_id="e7", action=ActionKind.FREEZE, amount_cents=0)
    )
