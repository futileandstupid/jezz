"""Falsification tests for escrow_fsm principal conservation and idempotency."""

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError, IdentifierStr, NonNegativeInt, PositiveInt

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

_EVENT_ID_STRATEGY = st.text(
    alphabet=st.characters(min_codepoint=97, max_codepoint=122),
    min_size=1,
    max_size=16,
)


def _assert_ledger_invariants(
    ledger: EscrowLedger,
    principal_cents: PositiveInt,
) -> None:
    """Verify principal conservation and closed-state iff zero-held invariant."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_rejected_event(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises an expected contract/domain error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _draw_step_event(
    data: st.DataObject,
    step_idx: NonNegativeInt,
    held_cents: NonNegativeInt,
) -> EscrowEvent:
    """Draw a valid or boundary-probing event for property testing."""
    action = data.draw(st.sampled_from(list(ActionKind)))
    ev_id: IdentifierStr = f"ev-{step_idx}"
    if action in (ActionKind.FREEZE, ActionKind.UNFREEZE):
        amount = data.draw(st.sampled_from([0, 0, 0, 1]))
        return EscrowEvent(event_id=ev_id, action=action, amount_cents=amount)
    max_amt = held_cents + 5
    amount = data.draw(st.integers(min_value=0, max_value=max_amt))
    return EscrowEvent(event_id=ev_id, action=action, amount_cents=amount)


@given(principal=st.integers(min_value=1, max_value=100_000), data=st.data())
def test_escrow_conserves_principal(
    principal: PositiveInt,
    data: st.DataObject,
) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed-state invariants."""
    ledger = open_escrow(principal)
    _assert_ledger_invariants(ledger, principal)
    steps = data.draw(st.integers(min_value=0, max_value=20))
    accepted: list[EscrowEvent] = []
    for idx in range(steps):
        event = _draw_step_event(data, idx, ledger.held_cents)
        try:
            next_ledger = apply_escrow_event(ledger, event)
        except _EXPECTED_ERRORS:
            continue
        _assert_ledger_invariants(next_ledger, principal)
        accepted.append(event)
        ledger = next_ledger
    replayed = replay_escrow_batch(principal, tuple(accepted))
    _assert_ledger_invariants(replayed, principal)
    assert replayed == ledger


def test_escrow_conserves_principal_boundary_cases() -> None:
    """Verify principal conservation and closed-state validation on direct model/open boundaries."""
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
    with pytest.raises(_EXPECTED_ERRORS):
        EscrowLedger(
            principal_cents=100,
            held_cents=0,
            released_cents=100,
            refunded_cents=0,
            state=EscrowState.FUNDED,
        )
    ledger = open_escrow(100)
    ledger = apply_escrow_event(
        ledger,
        EscrowEvent(event_id="rel-all", action=ActionKind.RELEASE, amount_cents=100),
    )
    _assert_ledger_invariants(ledger, 100)
    assert ledger.state == EscrowState.CLOSED


@given(principal=st.integers(min_value=2, max_value=100_000), data=st.data())
def test_duplicate_event_idempotency(
    principal: PositiveInt,
    data: st.DataObject,
) -> None:
    """INV-002: Duplicate event_ids are idempotent in any state; invalid payouts/amounts raise."""
    first_amt = data.draw(st.integers(min_value=1, max_value=principal - 1))
    payout_action = data.draw(st.sampled_from([ActionKind.RELEASE, ActionKind.REFUND]))
    ev_partial = EscrowEvent(
        event_id=data.draw(_EVENT_ID_STRATEGY),
        action=payout_action,
        amount_cents=first_amt,
    )
    ev_freeze = EscrowEvent(event_id="freeze-1", action=ActionKind.FREEZE, amount_cents=0)
    ev_unfreeze = EscrowEvent(event_id="unfreeze-1", action=ActionKind.UNFREEZE, amount_cents=0)

    funded_ledger = apply_escrow_event(open_escrow(principal), ev_partial)
    assert apply_escrow_event(funded_ledger, ev_partial) == funded_ledger

    frozen_ledger = apply_escrow_event(funded_ledger, ev_freeze)
    assert frozen_ledger.state == EscrowState.FROZEN
    assert apply_escrow_event(frozen_ledger, ev_partial) == frozen_ledger
    assert apply_escrow_event(frozen_ledger, ev_freeze) == frozen_ledger
    _expect_rejected_event(
        frozen_ledger,
        EscrowEvent(event_id="unseen-frozen-payout", action=payout_action, amount_cents=1),
    )

    unfrozen_ledger = apply_escrow_event(frozen_ledger, ev_unfreeze)
    assert unfrozen_ledger.state == EscrowState.FUNDED
    assert apply_escrow_event(unfrozen_ledger, ev_freeze) == unfrozen_ledger

    ev_close = EscrowEvent(
        event_id="close-rem",
        action=ActionKind.REFUND,
        amount_cents=unfrozen_ledger.held_cents,
    )
    closed_ledger = apply_escrow_event(unfrozen_ledger, ev_close)
    assert closed_ledger.state == EscrowState.CLOSED
    assert apply_escrow_event(closed_ledger, ev_partial) == closed_ledger
    assert apply_escrow_event(closed_ledger, ev_close) == closed_ledger
    _expect_rejected_event(
        closed_ledger,
        EscrowEvent(event_id="unseen-closed-payout", action=payout_action, amount_cents=1),
    )


def test_invalid_amounts_and_transitions_raise() -> None:
    """Verify invalid amounts and state transitions raise expected errors across states."""
    ledger = open_escrow(50)
    _expect_rejected_event(
        ledger,
        EscrowEvent(event_id="zero-rel", action=ActionKind.RELEASE, amount_cents=0),
    )
    _expect_rejected_event(
        ledger,
        EscrowEvent(event_id="over-ref", action=ActionKind.REFUND, amount_cents=51),
    )
    _expect_rejected_event(
        ledger,
        EscrowEvent(event_id="bad-frz", action=ActionKind.FREEZE, amount_cents=1),
    )
    _expect_rejected_event(
        ledger,
        EscrowEvent(event_id="bad-unfrz", action=ActionKind.UNFREEZE, amount_cents=0),
    )
    batch = (
        EscrowEvent(event_id="p1", action=ActionKind.RELEASE, amount_cents=20),
        EscrowEvent(event_id="p1", action=ActionKind.RELEASE, amount_cents=20),
        EscrowEvent(event_id="frz", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="p1", action=ActionKind.RELEASE, amount_cents=20),
    )
    replayed = replay_escrow_batch(50, batch)
    _assert_ledger_invariants(replayed, 50)
    assert replayed.released_cents == 20
    assert replayed.state == EscrowState.FROZEN
