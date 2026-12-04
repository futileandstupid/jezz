import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError

_DOMAIN_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _assert_raises_domain_error(ledger: EscrowLedger, event: EscrowEvent) -> None:
    with pytest.raises(_DOMAIN_ERRORS):
        apply_escrow_event(ledger, event)


def _verify_idempotency_across_states(principal_cents: int, release_amt: int) -> None:
    ledger = open_escrow(principal_cents)
    ev_rel = EscrowEvent(event_id="ev-rel", action=ActionKind.RELEASE, amount_cents=release_amt)
    funded_after_rel = apply_escrow_event(ledger, ev_rel)
    dup_rel = EscrowEvent(event_id="ev-rel", action=ActionKind.REFUND, amount_cents=1)
    assert apply_escrow_event(funded_after_rel, dup_rel) == funded_after_rel

    ev_freeze = EscrowEvent(event_id="ev-freeze", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(funded_after_rel, ev_freeze)
    assert frozen.state == EscrowState.FROZEN
    assert apply_escrow_event(frozen, ev_rel) == frozen
    assert apply_escrow_event(frozen, ev_freeze) == frozen

    unseen_payout = EscrowEvent(event_id="ev-frozen-pay", action=ActionKind.RELEASE, amount_cents=1)
    _assert_raises_domain_error(frozen, unseen_payout)

    ev_unfreeze = EscrowEvent(event_id="ev-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0)
    unfrozen = apply_escrow_event(frozen, ev_unfreeze)
    assert unfrozen.state == EscrowState.FUNDED

    ev_close = EscrowEvent(
        event_id="ev-close", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents,
    )
    closed = apply_escrow_event(unfrozen, ev_close)
    assert closed.state == EscrowState.CLOSED
    assert apply_escrow_event(closed, ev_rel) == closed
    assert apply_escrow_event(closed, ev_freeze) == closed
    assert apply_escrow_event(closed, ev_close) == closed

    unseen_closed = EscrowEvent(event_id="ev-closed-unseen", action=ActionKind.FREEZE, amount_cents=0)
    _assert_raises_domain_error(closed, unseen_closed)

    batch = (ev_rel, dup_rel, ev_freeze, ev_rel, ev_unfreeze, ev_close, ev_close)
    assert replay_escrow_batch(principal_cents, batch) == closed


def _verify_invalid_amounts_and_states(principal_cents: int) -> None:
    ledger = open_escrow(principal_cents)
    _assert_raises_domain_error(
        ledger, EscrowEvent(event_id="bad-rel-zero", action=ActionKind.RELEASE, amount_cents=0),
    )
    _assert_raises_domain_error(
        ledger, EscrowEvent(event_id="bad-ref-zero", action=ActionKind.REFUND, amount_cents=0),
    )
    _assert_raises_domain_error(
        ledger,
        EscrowEvent(
            event_id="bad-rel-over", action=ActionKind.RELEASE, amount_cents=principal_cents + 1,
        ),
    )
    _assert_raises_domain_error(
        ledger, EscrowEvent(event_id="bad-freeze-amt", action=ActionKind.FREEZE, amount_cents=1),
    )
    _assert_raises_domain_error(
        ledger, EscrowEvent(event_id="bad-unfreeze-funded", action=ActionKind.UNFREEZE, amount_cents=0),
    )


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    principal_cents = data.draw(st.integers(min_value=1, max_value=100_000))
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)

    n_events = data.draw(st.integers(min_value=0, max_value=20))
    applied_events: list[EscrowEvent] = []
    rejected_count = 0
    for _ in range(n_events):
        ev_id = data.draw(st.sampled_from(["e1", "e2", "e3", "e4", "e5", "e6"]))
        action = data.draw(st.sampled_from(list(ActionKind)))
        amount = data.draw(st.integers(min_value=0, max_value=principal_cents + 5))
        event = EscrowEvent(event_id=ev_id, action=action, amount_cents=amount)
        try:
            ledger = apply_escrow_event(ledger, event)
            applied_events.append(event)
        except _DOMAIN_ERRORS:
            rejected_count += 1
        _assert_ledger_invariants(ledger, principal_cents)

    replayed = replay_escrow_batch(principal_cents, tuple(applied_events))
    assert replayed == ledger
    assert len(applied_events) + rejected_count == n_events
    _assert_ledger_invariants(replayed, principal_cents)


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    principal_cents = data.draw(st.integers(min_value=2, max_value=50_000))
    release_amt = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    _verify_idempotency_across_states(principal_cents, release_amt)
    _verify_invalid_amounts_and_states(principal_cents)
