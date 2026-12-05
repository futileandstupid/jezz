from hypothesis import given
from hypothesis import strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

_REJECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert ledger.principal_cents == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _draw_valid_event(data: st.DataObject, ledger: EscrowLedger, step_idx: int) -> EscrowEvent:
    event_id = f"evt_{step_idx}"
    if ledger.state == EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    if ledger.held_cents == 0:
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action == ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=action, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


@given(
    principal_cents=st.integers(min_value=1, max_value=100_000),
    step_count=st.integers(min_value=0, max_value=12),
    data=st.data(),
)
def test_escrow_conserves_principal(
    principal_cents: int,
    step_count: int,
    data: st.DataObject,
) -> None:
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    applied_events: list[EscrowEvent] = []
    for step_idx in range(step_count):
        if ledger.state == EscrowState.CLOSED:
            break
        event = _draw_valid_event(data, ledger, step_idx)
        ledger = apply_escrow_event(ledger, event)
        applied_events.append(event)
        _assert_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(applied_events))
    _assert_ledger_invariants(replayed, principal_cents)
    assert replayed == ledger


def _assert_rejected(ledger: EscrowLedger, event: EscrowEvent) -> None:
    with pytest.raises(_REJECTED_ERRORS):
        apply_escrow_event(ledger, event)


@given(
    principal_cents=st.integers(min_value=10, max_value=50_000),
    release_cents=st.integers(min_value=1, max_value=9),
)
def test_duplicate_event_idempotency(principal_cents: int, release_cents: int) -> None:
    ledger = open_escrow(principal_cents)
    ev_release = EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=release_cents)
    after_release = apply_escrow_event(ledger, ev_release)
    assert apply_escrow_event(after_release, ev_release) == after_release

    ev_freeze = EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(after_release, ev_freeze)
    assert apply_escrow_event(frozen, ev_release) == frozen
    assert apply_escrow_event(frozen, ev_freeze) == frozen

    _assert_rejected(frozen, EscrowEvent(event_id="bad_rel", action=ActionKind.RELEASE, amount_cents=1))
    _assert_rejected(frozen, EscrowEvent(event_id="bad_ref", action=ActionKind.REFUND, amount_cents=1))

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0))
    ev_close = EscrowEvent(event_id="c1", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents)
    closed = apply_escrow_event(unfrozen, ev_close)
    assert closed.state == EscrowState.CLOSED
    assert apply_escrow_event(closed, ev_close) == closed
    assert apply_escrow_event(closed, ev_release) == closed
    _assert_rejected(closed, EscrowEvent(event_id="unseen_c", action=ActionKind.FREEZE, amount_cents=0))
    _assert_rejected(closed, EscrowEvent(event_id="unseen_r", action=ActionKind.RELEASE, amount_cents=1))


def test_invalid_amounts_and_transitions() -> None:
    with pytest.raises(_REJECTED_ERRORS):
        open_escrow(0)
    ledger = open_escrow(100)
    _assert_rejected(ledger, EscrowEvent(event_id="z_rel", action=ActionKind.RELEASE, amount_cents=0))
    _assert_rejected(ledger, EscrowEvent(event_id="z_ref", action=ActionKind.REFUND, amount_cents=0))
    _assert_rejected(ledger, EscrowEvent(event_id="over", action=ActionKind.RELEASE, amount_cents=101))
    _assert_rejected(ledger, EscrowEvent(event_id="bad_f", action=ActionKind.FREEZE, amount_cents=1))
    _assert_rejected(ledger, EscrowEvent(event_id="bad_u", action=ActionKind.UNFREEZE, amount_cents=0))
    batch = (
        EscrowEvent(event_id="b1", action=ActionKind.RELEASE, amount_cents=40),
        EscrowEvent(event_id="b1", action=ActionKind.RELEASE, amount_cents=40),
        EscrowEvent(event_id="b2", action=ActionKind.REFUND, amount_cents=60),
    )
    final_ledger = replay_escrow_batch(100, batch)
    _assert_ledger_invariants(final_ledger, 100)
    assert final_ledger.state == EscrowState.CLOSED
    assert final_ledger.released_cents == 40
    assert final_ledger.refunded_cents == 60
