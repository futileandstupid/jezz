"""Falsification tests for the escrow milestone finite state machine."""

import icontract
import pytest
from hypothesis import given, strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Verify principal conservation and closed-state zero-balance invariants."""
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert ledger.principal_cents == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _assert_duplicate_idempotent(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Verify replaying an already-applied event_id returns the ledger unchanged."""
    replayed = apply_escrow_event(ledger, event)
    assert replayed == ledger


def _assert_invalid_transition(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Verify an invalid transition raises a bounded contract or validation error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed invariant."""
    principal_cents = data.draw(st.integers(min_value=1, max_value=100_000))
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    steps = data.draw(st.integers(min_value=1, max_value=15))
    applied_events: list[EscrowEvent] = []
    for step_idx in range(steps):
        if ledger.state == EscrowState.CLOSED:
            break
        event_id = f"evt-{step_idx}"
        if ledger.state == EscrowState.FROZEN:
            event = EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
        else:
            action = data.draw(
                st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
            )
            amount = (
                0
                if action == ActionKind.FREEZE
                else data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
            )
            event = EscrowEvent(event_id=event_id, action=action, amount_cents=amount)
        applied_events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
    batch_ledger = replay_escrow_batch(principal_cents, tuple(applied_events))
    _assert_ledger_invariants(batch_ledger, principal_cents)
    assert batch_ledger == ledger


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid payouts/amounts raise."""
    principal_cents = data.draw(st.integers(min_value=2, max_value=50_000))
    release_amt = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    first_evt = EscrowEvent(event_id="evt-release", action=ActionKind.RELEASE, amount_cents=release_amt)
    funded_ledger = apply_escrow_event(open_escrow(principal_cents), first_evt)
    _assert_duplicate_idempotent(funded_ledger, first_evt)
    _assert_invalid_transition(
        funded_ledger,
        EscrowEvent(event_id="evt-zero-rel", action=ActionKind.RELEASE, amount_cents=0),
    )
    _assert_invalid_transition(
        funded_ledger,
        EscrowEvent(
            event_id="evt-over-rel",
            action=ActionKind.REFUND,
            amount_cents=funded_ledger.held_cents + 1,
        ),
    )
    freeze_evt = EscrowEvent(event_id="evt-freeze", action=ActionKind.FREEZE, amount_cents=0)
    frozen_ledger = apply_escrow_event(funded_ledger, freeze_evt)
    _assert_duplicate_idempotent(frozen_ledger, first_evt)
    _assert_duplicate_idempotent(frozen_ledger, freeze_evt)
    _assert_invalid_transition(
        frozen_ledger,
        EscrowEvent(event_id="evt-frozen-rel", action=ActionKind.RELEASE, amount_cents=1),
    )
    unfreeze_evt = EscrowEvent(event_id="evt-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0)
    unfrozen_ledger = apply_escrow_event(frozen_ledger, unfreeze_evt)
    close_evt = EscrowEvent(
        event_id="evt-close", action=ActionKind.REFUND, amount_cents=unfrozen_ledger.held_cents
    )
    closed_ledger = apply_escrow_event(unfrozen_ledger, close_evt)
    _assert_duplicate_idempotent(closed_ledger, first_evt)
    _assert_duplicate_idempotent(closed_ledger, close_evt)
    _assert_invalid_transition(
        closed_ledger,
        EscrowEvent(event_id="evt-closed-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0),
    )
