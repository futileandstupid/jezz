"""Property-based and contract falsification tests for the escrow milestone FSM."""

from typing import Final

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError, PositiveInt

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

_EXPECTED_ERRORS: Final = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _check_ledger_invariants(ledger: EscrowLedger, principal_cents: PositiveInt) -> None:
    """Verify principal conservation and closed-state zero-balance invariants."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state is EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_escrow_error(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises a domain or contract error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _draw_valid_event(
    data: st.DataObject,
    ledger: EscrowLedger,
    step_idx: int,
) -> EscrowEvent:
    """Draw a valid next event (including occasional duplicate IDs) for the current state."""
    if len(ledger.applied_event_ids) > 0 and data.draw(st.booleans()):
        dup_id = data.draw(st.sampled_from(ledger.applied_event_ids))
        action = data.draw(st.sampled_from(ActionKind))
        return EscrowEvent(event_id=dup_id, action=action, amount_cents=0)
    event_id = f"evt-{step_idx}"
    if ledger.state is EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    if ledger.state is EscrowState.CLOSED:
        dup_id = data.draw(st.sampled_from(ledger.applied_event_ids))
        return EscrowEvent(event_id=dup_id, action=ActionKind.RELEASE, amount_cents=1)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action is ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closes iff held == 0."""
    principal_cents = data.draw(st.integers(min_value=1, max_value=100_000))
    num_steps = data.draw(st.integers(min_value=0, max_value=20))
    ledger = open_escrow(principal_cents)
    _check_ledger_invariants(ledger, principal_cents)
    events: list[EscrowEvent] = []
    for idx in range(num_steps):
        if ledger.state is EscrowState.CLOSED and not ledger.applied_event_ids:
            break
        event = _draw_valid_event(data, ledger, idx)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _check_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(events))
    _check_ledger_invariants(replayed, principal_cents)
    assert replayed == ledger


def _check_invalid_transitions(funded_ledger: EscrowLedger) -> None:
    """Verify payouts when FROZEN/CLOSED and invalid amounts or actions raise errors."""
    _expect_escrow_error(
        funded_ledger, EscrowEvent(event_id="bad-zero-rel", action=ActionKind.RELEASE, amount_cents=0)
    )
    _expect_escrow_error(
        funded_ledger,
        EscrowEvent(
            event_id="bad-over-ref",
            action=ActionKind.REFUND,
            amount_cents=funded_ledger.held_cents + 1,
        ),
    )
    _expect_escrow_error(
        funded_ledger, EscrowEvent(event_id="bad-frz-amt", action=ActionKind.FREEZE, amount_cents=1)
    )
    _expect_escrow_error(
        funded_ledger, EscrowEvent(event_id="bad-unfrz", action=ActionKind.UNFREEZE, amount_cents=0)
    )
    frozen = apply_escrow_event(
        funded_ledger, EscrowEvent(event_id="frz-1", action=ActionKind.FREEZE, amount_cents=0)
    )
    _expect_escrow_error(
        frozen, EscrowEvent(event_id="bad-rel-frz", action=ActionKind.RELEASE, amount_cents=1)
    )
    _expect_escrow_error(
        frozen, EscrowEvent(event_id="bad-ref-frz", action=ActionKind.REFUND, amount_cents=1)
    )
    _expect_escrow_error(
        frozen, EscrowEvent(event_id="bad-unfrz-amt", action=ActionKind.UNFREEZE, amount_cents=1)
    )
    closed = apply_escrow_event(
        funded_ledger,
        EscrowEvent(
            event_id="close-all", action=ActionKind.RELEASE, amount_cents=funded_ledger.held_cents
        ),
    )
    assert closed.state is EscrowState.CLOSED
    _expect_escrow_error(
        closed, EscrowEvent(event_id="bad-rel-cls", action=ActionKind.RELEASE, amount_cents=1)
    )
    _expect_escrow_error(
        closed, EscrowEvent(event_id="bad-frz-cls", action=ActionKind.FREEZE, amount_cents=0)
    )


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent in any state; invalid transitions raise."""
    principal_cents = data.draw(st.integers(min_value=2, max_value=100_000))
    partial = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    ledger = open_escrow(principal_cents)
    rel_evt = EscrowEvent(event_id="evt-rel", action=ActionKind.RELEASE, amount_cents=partial)
    ledger = apply_escrow_event(ledger, rel_evt)
    assert apply_escrow_event(ledger, rel_evt) == ledger
    frz_evt = EscrowEvent(event_id="evt-frz", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(ledger, frz_evt)
    assert apply_escrow_event(frozen, frz_evt) == frozen
    assert apply_escrow_event(frozen, rel_evt) == frozen
    unfrz_evt = EscrowEvent(event_id="evt-unfrz", action=ActionKind.UNFREEZE, amount_cents=0)
    unfrozen = apply_escrow_event(frozen, unfrz_evt)
    close_evt = EscrowEvent(
        event_id="evt-close", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents
    )
    closed = apply_escrow_event(unfrozen, close_evt)
    assert closed.state is EscrowState.CLOSED
    assert apply_escrow_event(closed, close_evt) == closed
    assert apply_escrow_event(closed, frz_evt) == closed
    replayed = replay_escrow_batch(
        principal_cents, (rel_evt, rel_evt, frz_evt, frz_evt, unfrz_evt, close_evt, close_evt)
    )
    assert replayed == closed
    _check_invalid_transitions(ledger)
    with pytest.raises(_EXPECTED_ERRORS):
        open_escrow(0)
