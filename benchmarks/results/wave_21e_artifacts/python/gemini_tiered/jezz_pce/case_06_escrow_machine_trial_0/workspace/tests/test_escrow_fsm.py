"""Falsification tests for escrow milestone state machine invariants."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError

_REJECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Verify principal conservation and CLOSED-iff-zero-held invariants."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state is EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_rejected(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid or disallowed event raises an expected error."""
    with pytest.raises(_REJECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _draw_valid_event(
    ledger: EscrowLedger, data: st.DataObject, idx: int
) -> EscrowEvent:
    """Draw a valid next event for the current non-closed escrow state."""
    event_id = f"ev-{idx}"
    if ledger.state is EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from([ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE])
    )
    if action is ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


@given(
    principal_cents=st.integers(min_value=1, max_value=1_000_000),
    data=st.data(),
)
def test_escrow_conserves_principal(
    principal_cents: int, data: st.DataObject
) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and CLOSED-iff-zero-held."""
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    steps = data.draw(st.integers(min_value=1, max_value=12))
    events: list[EscrowEvent] = []
    for idx in range(steps):
        if ledger.state is EscrowState.CLOSED:
            break
        event = _draw_valid_event(ledger, data, idx)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(events))
    _assert_ledger_invariants(replayed, principal_cents)
    assert replayed == ledger


@given(
    principal_cents=st.integers(min_value=2, max_value=100_000),
    data=st.data(),
)
def test_duplicate_event_idempotency(
    principal_cents: int, data: st.DataObject
) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid payouts or amounts fail."""
    ledger = open_escrow(principal_cents)
    first_amt = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    ev_rel = EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=first_amt)
    funded = apply_escrow_event(ledger, ev_rel)
    assert apply_escrow_event(funded, ev_rel) == funded
    ev_frz = EscrowEvent(event_id="ev-2", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(funded, ev_frz)
    assert apply_escrow_event(frozen, ev_rel) == frozen
    assert apply_escrow_event(frozen, ev_frz) == frozen
    _expect_rejected(frozen, EscrowEvent(event_id="bad-rel", action=ActionKind.RELEASE, amount_cents=1))
    _expect_rejected(frozen, EscrowEvent(event_id="bad-ref", action=ActionKind.REFUND, amount_cents=1))
    ev_unfrz = EscrowEvent(event_id="ev-3", action=ActionKind.UNFREEZE, amount_cents=0)
    unfrozen = apply_escrow_event(frozen, ev_unfrz)
    _expect_rejected(unfrozen, EscrowEvent(event_id="bad-zero", action=ActionKind.RELEASE, amount_cents=0))
    _expect_rejected(
        unfrozen,
        EscrowEvent(event_id="bad-over", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents + 1),
    )
    _expect_rejected(unfrozen, EscrowEvent(event_id="bad-frz", action=ActionKind.FREEZE, amount_cents=1))
    ev_close = EscrowEvent(event_id="ev-4", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents)
    closed = apply_escrow_event(unfrozen, ev_close)
    assert closed.state is EscrowState.CLOSED
    assert apply_escrow_event(closed, ev_close) == closed
    assert apply_escrow_event(closed, ev_rel) == closed
    _expect_rejected(closed, EscrowEvent(event_id="bad-closed", action=ActionKind.RELEASE, amount_cents=1))
    batch = (ev_rel, ev_rel, ev_frz, ev_frz, ev_unfrz, ev_close, ev_close)
    assert replay_escrow_batch(principal_cents, batch) == closed
