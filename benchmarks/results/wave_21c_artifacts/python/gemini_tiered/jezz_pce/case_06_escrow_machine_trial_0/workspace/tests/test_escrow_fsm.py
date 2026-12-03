"""Property-based and unit falsification tests for the escrow milestone FSM."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Assert principal conservation and closed-state invariants on a ledger."""
    assert ledger.principal_cents == principal_cents
    assert (
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents
        == principal_cents
    )
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)
    assert ledger.held_cents >= 0
    assert ledger.released_cents >= 0
    assert ledger.refunded_cents >= 0


def _assert_invalid_event_raises(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises a domain or contract error."""
    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        apply_escrow_event(ledger, event)


def _assert_duplicate_is_idempotent(
    ledger: EscrowLedger,
    seen_event: EscrowEvent,
) -> None:
    """Assert that replaying a seen event_id returns the ledger unchanged."""
    replayed = apply_escrow_event(ledger, seen_event)
    assert replayed == ledger


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """Verify every reachable ledger conserves principal and closed-state invariants."""
    principal_cents = data.draw(st.integers(min_value=1, max_value=1_000_000))
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    num_steps = data.draw(st.integers(min_value=1, max_value=20))
    events: list[EscrowEvent] = []
    for step_idx in range(num_steps):
        if ledger.state == EscrowState.CLOSED:
            break
        if ledger.state == EscrowState.FROZEN:
            action = ActionKind.UNFREEZE
            amount_cents = 0
        else:
            action = data.draw(
                st.sampled_from(
                    (ActionKind.FREEZE, ActionKind.RELEASE, ActionKind.REFUND)
                )
            )
            amount_cents = (
                0
                if action == ActionKind.FREEZE
                else data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
            )
        event = EscrowEvent(
            event_id=f"evt-{step_idx}",
            action=action,
            amount_cents=amount_cents,
        )
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
        events.append(event)
    replayed = replay_escrow_batch(principal_cents, tuple(events))
    _assert_ledger_invariants(replayed, principal_cents)
    assert replayed == ledger


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """Verify duplicate event_ids are idempotent in any state and invalid transitions fail."""
    principal_cents = data.draw(st.integers(min_value=2, max_value=100_000))
    partial_cents = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    e_rel = EscrowEvent(
        event_id="evt-release-1",
        action=ActionKind.RELEASE,
        amount_cents=partial_cents,
    )
    e_freeze = EscrowEvent(event_id="evt-freeze", action=ActionKind.FREEZE, amount_cents=0)
    e_unfreeze = EscrowEvent(
        event_id="evt-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0
    )
    e_close = EscrowEvent(
        event_id="evt-close",
        action=ActionKind.REFUND,
        amount_cents=principal_cents - partial_cents,
    )

    funded_ledger = apply_escrow_event(open_escrow(principal_cents), e_rel)
    _assert_duplicate_is_idempotent(funded_ledger, e_rel)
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

    frozen_ledger = apply_escrow_event(funded_ledger, e_freeze)
    _assert_duplicate_is_idempotent(frozen_ledger, e_rel)
    _assert_duplicate_is_idempotent(frozen_ledger, e_freeze)
    _assert_invalid_event_raises(
        frozen_ledger,
        EscrowEvent(event_id="bad-frozen-rel", action=ActionKind.RELEASE, amount_cents=1),
    )
    _assert_invalid_event_raises(
        frozen_ledger,
        EscrowEvent(event_id="bad-frozen-ref", action=ActionKind.REFUND, amount_cents=1),
    )
    _assert_invalid_event_raises(
        frozen_ledger,
        EscrowEvent(event_id="bad-unfreeze-amt", action=ActionKind.UNFREEZE, amount_cents=1),
    )

    unfrozen_ledger = apply_escrow_event(frozen_ledger, e_unfreeze)
    closed_ledger = apply_escrow_event(unfrozen_ledger, e_close)
    assert closed_ledger.state == EscrowState.CLOSED
    _assert_duplicate_is_idempotent(closed_ledger, e_rel)
    _assert_duplicate_is_idempotent(closed_ledger, e_close)
    _assert_invalid_event_raises(
        closed_ledger,
        EscrowEvent(event_id="bad-closed-rel", action=ActionKind.RELEASE, amount_cents=1),
    )
    _assert_invalid_event_raises(
        closed_ledger,
        EscrowEvent(event_id="bad-closed-freeze", action=ActionKind.FREEZE, amount_cents=0),
    )


def test_open_escrow_and_batch_replay_errors() -> None:
    """Verify invalid principal raises and empty batch replay returns initial funded ledger."""
    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        open_escrow(0)
    initial = replay_escrow_batch(500, ())
    _assert_ledger_invariants(initial, 500)
    assert initial.state.value == "funded"
    assert initial.applied_event_ids == ()
