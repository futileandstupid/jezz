"""Falsification tests for the escrow milestone state machine."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from escrow_fsm.contracts import (
    ActionKind,
    EscrowEvent,
    EscrowLedger,
    EscrowState,
)
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

type _InvalidErrors = tuple[type[Exception], ...]
_EXPECTED_ERRORS: _InvalidErrors = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _assert_ledger_invariants(ledger: EscrowLedger, expected_principal: int) -> None:
    """Verify principal conservation and closure invariants on a ledger."""
    assert ledger.principal_cents == expected_principal
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == ledger.principal_cents
    assert (ledger.state is EscrowState.CLOSED) == (ledger.held_cents == 0)


def _draw_valid_event(
    ledger: EscrowLedger,
    step_index: int,
    data: st.DataObject,
) -> EscrowEvent:
    """Draw a valid next event for the current ledger state."""
    event_id = f"evt-{step_index}"
    if ledger.state is EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action is ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=action, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


@given(
    principal_cents=st.integers(min_value=1, max_value=1_000_000),
    data=st.data(),
)
def test_escrow_conserves_principal(principal_cents: int, data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closure."""
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    events: list[EscrowEvent] = []
    steps = data.draw(st.integers(min_value=0, max_value=12))
    for idx in range(steps):
        if ledger.state is EscrowState.CLOSED:
            break
        event = _draw_valid_event(ledger, idx, data)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(events))
    _assert_ledger_invariants(replayed, principal_cents)
    assert replayed == ledger


def _expect_invalid_transition(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises a contract or value error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _verify_funded_errors(ledger: EscrowLedger) -> None:
    """Assert invalid amounts and actions in FUNDED state raise errors."""
    _expect_invalid_transition(
        ledger, EscrowEvent(event_id="bad-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0)
    )
    _expect_invalid_transition(
        ledger, EscrowEvent(event_id="bad-freeze-amt", action=ActionKind.FREEZE, amount_cents=1)
    )
    _expect_invalid_transition(
        ledger, EscrowEvent(event_id="bad-rel-zero", action=ActionKind.RELEASE, amount_cents=0)
    )
    _expect_invalid_transition(
        ledger,
        EscrowEvent(
            event_id="bad-ref-over",
            action=ActionKind.REFUND,
            amount_cents=ledger.held_cents + 1,
        ),
    )


def _verify_frozen_and_closed_errors(
    frozen: EscrowLedger,
    closed: EscrowLedger,
    seen_id: str,
) -> None:
    """Assert frozen/closed payout rejections and duplicate idempotency."""
    _expect_invalid_transition(
        frozen, EscrowEvent(event_id="frozen-rel", action=ActionKind.RELEASE, amount_cents=1)
    )
    _expect_invalid_transition(
        frozen, EscrowEvent(event_id="frozen-ref", action=ActionKind.REFUND, amount_cents=1)
    )
    _expect_invalid_transition(
        frozen, EscrowEvent(event_id="frozen-frz", action=ActionKind.FREEZE, amount_cents=0)
    )
    _expect_invalid_transition(
        frozen, EscrowEvent(event_id="frozen-unf-amt", action=ActionKind.UNFREEZE, amount_cents=1)
    )
    assert apply_escrow_event(
        frozen, EscrowEvent(event_id=seen_id, action=ActionKind.RELEASE, amount_cents=1)
    ) == frozen
    _expect_invalid_transition(
        closed, EscrowEvent(event_id="closed-unseen", action=ActionKind.FREEZE, amount_cents=0)
    )
    assert apply_escrow_event(
        closed, EscrowEvent(event_id=seen_id, action=ActionKind.REFUND, amount_cents=0)
    ) == closed


@given(
    principal_cents=st.integers(min_value=2, max_value=1_000_000),
    data=st.data(),
)
def test_duplicate_event_idempotency(principal_cents: int, data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid payouts/amounts raise."""
    with pytest.raises(_EXPECTED_ERRORS):
        open_escrow(0)
    ledger = open_escrow(principal_cents)
    _verify_funded_errors(ledger)
    first_amt = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=first_amt)
    funded_after = apply_escrow_event(ledger, e1)
    assert apply_escrow_event(funded_after, e1) == funded_after
    e2 = EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(funded_after, e2)
    e3 = EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0)
    unfrozen = apply_escrow_event(frozen, e3)
    e4 = EscrowEvent(
        event_id="e4", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents
    )
    closed = apply_escrow_event(unfrozen, e4)
    _verify_frozen_and_closed_errors(frozen, closed, "e1")
    batch = replay_escrow_batch(principal_cents, (e1, e1, e2, e2, e3, e4, e1))
    assert batch == closed
