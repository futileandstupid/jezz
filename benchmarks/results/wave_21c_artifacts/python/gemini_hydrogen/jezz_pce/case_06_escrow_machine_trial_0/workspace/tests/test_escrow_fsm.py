"""Falsification and invariant tests for the escrow milestone state machine."""

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError, PositiveInt
import pytest

from escrow_fsm.contracts import (
    ActionKind,
    EscrowEvent,
    EscrowLedger,
    EscrowState,
)
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

type ExpectedError = tuple[type[Exception], ...]

_REJECTED_ERRORS: ExpectedError = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _assert_ledger_invariants(
    ledger: EscrowLedger,
    principal_cents: PositiveInt,
) -> None:
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert ledger.principal_cents == principal_cents
    assert (ledger.state is EscrowState.CLOSED) == (ledger.held_cents == 0)


def _assert_rejected(ledger: EscrowLedger, event: EscrowEvent) -> None:
    with pytest.raises(_REJECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _assert_duplicate_idempotent(
    ledger: EscrowLedger,
    seen_id: str,
    action: ActionKind,
    amount_cents: int,
) -> None:
    dup = EscrowEvent(event_id=seen_id, action=action, amount_cents=amount_cents)
    assert apply_escrow_event(ledger, dup) == ledger


def _verify_frozen_step(
    data: st.DataObject,
    ledger: EscrowLedger,
    event_id: str,
    events: list[EscrowEvent],
) -> EscrowLedger:
    event = EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    if data.draw(st.booleans()):
        events.append(event)
        return apply_escrow_event(ledger, event)
    return ledger


def _verify_funded_step(
    data: st.DataObject,
    ledger: EscrowLedger,
    event_id: str,
    events: list[EscrowEvent],
) -> EscrowLedger:
    choice = data.draw(st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE)))
    amount = 0
    if choice is not ActionKind.FREEZE:
        amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    event = EscrowEvent(event_id=event_id, action=choice, amount_cents=amount)
    events.append(event)
    return apply_escrow_event(ledger, event)


@given(st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable ledger conserves principal and closed-iff-zero-held."""
    principal = data.draw(st.integers(min_value=1, max_value=1_000_000))
    steps = data.draw(st.integers(min_value=1, max_value=20))
    ledger = open_escrow(principal)
    _assert_ledger_invariants(ledger, principal)
    events: list[EscrowEvent] = []
    for idx in range(steps):
        if ledger.state is EscrowState.CLOSED:
            break
        event_id = f"evt-{idx}"
        if ledger.state is EscrowState.FROZEN:
            ledger = _verify_frozen_step(data, ledger, event_id, events)
        else:
            ledger = _verify_funded_step(data, ledger, event_id, events)
        _assert_ledger_invariants(ledger, principal)
    replayed = replay_escrow_batch(principal, tuple(events))
    assert replayed == ledger
    _assert_ledger_invariants(replayed, principal)


@given(st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid actions/states raise."""
    principal = data.draw(st.integers(min_value=2, max_value=100_000))
    release_amt = data.draw(st.integers(min_value=1, max_value=principal - 1))
    ledger = open_escrow(principal)
    first = EscrowEvent(event_id="evt-0", action=ActionKind.RELEASE, amount_cents=release_amt)
    funded = apply_escrow_event(ledger, first)
    _assert_duplicate_idempotent(funded, "evt-0", ActionKind.REFUND, 1)
    _assert_rejected(funded, EscrowEvent(event_id="bad-zero", action=ActionKind.RELEASE, amount_cents=0))
    _assert_rejected(funded, EscrowEvent(event_id="bad-over", action=ActionKind.REFUND, amount_cents=funded.held_cents + 1))
    _assert_rejected(funded, EscrowEvent(event_id="bad-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0))
    _assert_rejected(funded, EscrowEvent(event_id="bad-freeze-amt", action=ActionKind.FREEZE, amount_cents=1))

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="evt-freeze", action=ActionKind.FREEZE, amount_cents=0))
    _assert_duplicate_idempotent(frozen, "evt-0", ActionKind.RELEASE, 1)
    _assert_rejected(frozen, EscrowEvent(event_id="bad-rel-frozen", action=ActionKind.RELEASE, amount_cents=1))
    _assert_rejected(frozen, EscrowEvent(event_id="bad-ref-frozen", action=ActionKind.REFUND, amount_cents=1))
    _assert_rejected(frozen, EscrowEvent(event_id="bad-unf-amt", action=ActionKind.UNFREEZE, amount_cents=1))

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="evt-unfreeze", action=ActionKind.UNFREEZE, amount_cents=0))
    closed = apply_escrow_event(unfrozen, EscrowEvent(event_id="evt-close", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents))
    assert closed.state is EscrowState.CLOSED
    _assert_duplicate_idempotent(closed, "evt-close", ActionKind.FREEZE, 0)
    _assert_rejected(closed, EscrowEvent(event_id="bad-closed", action=ActionKind.RELEASE, amount_cents=1))

    batch = (first, EscrowEvent(event_id="evt-0", action=ActionKind.REFUND, amount_cents=1))
    assert replay_escrow_batch(principal, batch) == funded
