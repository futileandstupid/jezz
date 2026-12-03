import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError

_EVENT_ID_ST = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-",
    min_size=1,
    max_size=24,
)
_ACTION_ST = st.sampled_from(tuple(ActionKind))
_AMOUNT_ST = st.integers(min_value=0, max_value=10_000)
_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Assert principal conservation and closed-state zero-balance invariants."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_transition_error(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid escrow event raises a contract or value error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


@given(
    principal_cents=st.integers(min_value=1, max_value=50_000),
    data=st.data(),
)
def test_escrow_conserves_principal(
    principal_cents: int,
    data: st.DataObject,
) -> None:
    """Every reachable EscrowLedger conserves principal and closes iff held_cents == 0."""
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    accepted: list[EscrowEvent] = []
    num_steps = data.draw(st.integers(min_value=1, max_value=20))
    for _ in range(num_steps):
        event = EscrowEvent(
            event_id=data.draw(_EVENT_ID_ST),
            action=data.draw(_ACTION_ST),
            amount_cents=data.draw(_AMOUNT_ST),
        )
        try:
            next_ledger = apply_escrow_event(ledger, event)
        except _EXPECTED_ERRORS:
            continue
        accepted.append(event)
        ledger = next_ledger
        _assert_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(accepted))
    assert replayed == ledger
    _assert_ledger_invariants(replayed, principal_cents)


@given(
    principal_cents=st.integers(min_value=10, max_value=10_000),
    data=st.data(),
)
def test_duplicate_event_idempotency(
    principal_cents: int,
    data: st.DataObject,
) -> None:
    """Duplicate event_ids are idempotent in all states; frozen/closed payouts fail."""
    ledger = open_escrow(principal_cents)
    release_amt = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    ev_release = EscrowEvent(
        event_id="ev-1",
        action=ActionKind.RELEASE,
        amount_cents=release_amt,
    )
    ledger = apply_escrow_event(ledger, ev_release)
    dup_ev = EscrowEvent(
        event_id="ev-1",
        action=data.draw(_ACTION_ST),
        amount_cents=data.draw(_AMOUNT_ST),
    )
    assert apply_escrow_event(ledger, dup_ev) == ledger
    ev_freeze = EscrowEvent(event_id="ev-freeze", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(ledger, ev_freeze)
    assert frozen.state == EscrowState.FROZEN
    assert apply_escrow_event(frozen, dup_ev) == frozen
    assert apply_escrow_event(frozen, ev_freeze) == frozen
    _expect_transition_error(
        frozen,
        EscrowEvent(event_id="ev-bad-rel", action=ActionKind.RELEASE, amount_cents=1),
    )
    _expect_transition_error(
        frozen,
        EscrowEvent(event_id="ev-bad-ref", action=ActionKind.REFUND, amount_cents=1),
    )
    unfrozen = apply_escrow_event(
        frozen,
        EscrowEvent(event_id="ev-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0),
    )
    closed = apply_escrow_event(
        unfrozen,
        EscrowEvent(event_id="ev-close", action=ActionKind.RELEASE, amount_cents=unfrozen.held_cents),
    )
    assert closed.state == EscrowState.CLOSED
    assert apply_escrow_event(closed, dup_ev) == closed
    _expect_transition_error(
        closed,
        EscrowEvent(event_id="ev-unseen-freeze", action=ActionKind.FREEZE, amount_cents=0),
    )
    _expect_transition_error(
        closed,
        EscrowEvent(event_id="ev-unseen-rel", action=ActionKind.RELEASE, amount_cents=1),
    )


def test_invalid_escrow_amounts_and_states() -> None:
    """Invalid initial principal, zero/over-budget payouts, and bad freeze/unfreeze fail."""
    with pytest.raises(_EXPECTED_ERRORS):
        open_escrow(0)
    with pytest.raises(_EXPECTED_ERRORS):
        EscrowEvent(event_id="", action=ActionKind.FREEZE, amount_cents=0)
    with pytest.raises(_EXPECTED_ERRORS):
        EscrowEvent(event_id="ev-neg", action=ActionKind.RELEASE, amount_cents=-1)
    ledger = open_escrow(100)
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="ev-zero-rel", action=ActionKind.RELEASE, amount_cents=0),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="ev-over-rel", action=ActionKind.RELEASE, amount_cents=101),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="ev-zero-ref", action=ActionKind.REFUND, amount_cents=0),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="ev-over-ref", action=ActionKind.REFUND, amount_cents=101),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="ev-bad-freeze", action=ActionKind.FREEZE, amount_cents=1),
    )
    _expect_transition_error(
        ledger,
        EscrowEvent(event_id="ev-bad-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0),
    )
