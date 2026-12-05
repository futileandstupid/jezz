from __future__ import annotations

import icontract
import pytest
from hypothesis import given, strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Verify principal conservation and closed-state zero-held invariants."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _assert_invalid_event_raises(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises a contract or value error."""
    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        apply_escrow_event(ledger, event)


def _assert_duplicate_noop(
    ledger: EscrowLedger,
    dup_id: str,
    action: ActionKind,
    amount: int,
) -> None:
    """Assert that replaying an already-applied event_id returns ledger unchanged."""
    dup_event = EscrowEvent(event_id=dup_id, action=action, amount_cents=amount)
    assert apply_escrow_event(ledger, dup_event) == ledger


def _build_valid_event(
    data: st.DataObject,
    ledger: EscrowLedger,
    event_id: str,
) -> EscrowEvent:
    """Construct a valid EscrowEvent for the current non-closed ledger state."""
    if ledger.state == EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action == ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=action, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed invariant."""
    principal = data.draw(st.integers(min_value=1, max_value=100_000))
    ledger = open_escrow(principal)
    _assert_ledger_invariants(ledger, principal)
    num_steps = data.draw(st.integers(min_value=1, max_value=20))
    events: list[EscrowEvent] = []
    for idx in range(num_steps):
        if ledger.state == EscrowState.CLOSED:
            break
        event = _build_valid_event(data, ledger, f"evt-{idx}")
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal)
    replayed = replay_escrow_batch(principal, tuple(events))
    assert replayed == ledger
    _assert_ledger_invariants(replayed, principal)


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid transitions/amounts raise."""
    principal = data.draw(st.integers(min_value=2, max_value=50_000))
    first_release = data.draw(st.integers(min_value=1, max_value=principal - 1))
    ledger = open_escrow(principal)
    funded_ledger = apply_escrow_event(
        ledger,
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=first_release),
    )
    dup_action = data.draw(st.sampled_from(tuple(ActionKind)))
    dup_amount = data.draw(st.integers(min_value=0, max_value=principal))
    _assert_duplicate_noop(funded_ledger, "e1", dup_action, dup_amount)
    _assert_invalid_event_raises(
        funded_ledger,
        EscrowEvent(event_id="bad-zero", action=ActionKind.RELEASE, amount_cents=0),
    )
    _assert_invalid_event_raises(
        funded_ledger,
        EscrowEvent(
            event_id="bad-over",
            action=ActionKind.REFUND,
            amount_cents=funded_ledger.held_cents + 1,
        ),
    )
    _assert_invalid_event_raises(
        funded_ledger,
        EscrowEvent(event_id="bad-freeze-amt", action=ActionKind.FREEZE, amount_cents=1),
    )
    frozen_ledger = apply_escrow_event(
        funded_ledger,
        EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0),
    )
    _assert_duplicate_noop(frozen_ledger, "e1", dup_action, dup_amount)
    _assert_duplicate_noop(frozen_ledger, "e2", dup_action, dup_amount)
    _assert_invalid_event_raises(
        frozen_ledger,
        EscrowEvent(event_id="frozen-rel", action=ActionKind.RELEASE, amount_cents=1),
    )
    _assert_invalid_event_raises(
        frozen_ledger,
        EscrowEvent(event_id="frozen-ref", action=ActionKind.REFUND, amount_cents=1),
    )
    unfrozen = apply_escrow_event(
        frozen_ledger,
        EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0),
    )
    closed_ledger = apply_escrow_event(
        unfrozen,
        EscrowEvent(
            event_id="e4",
            action=ActionKind.REFUND,
            amount_cents=unfrozen.held_cents,
        ),
    )
    assert closed_ledger.state.value == "closed"
    _assert_duplicate_noop(closed_ledger, "e1", dup_action, dup_amount)
    _assert_duplicate_noop(closed_ledger, "e4", dup_action, dup_amount)
    _assert_invalid_event_raises(
        closed_ledger,
        EscrowEvent(event_id="closed-unseen", action=ActionKind.FREEZE, amount_cents=0),
    )
