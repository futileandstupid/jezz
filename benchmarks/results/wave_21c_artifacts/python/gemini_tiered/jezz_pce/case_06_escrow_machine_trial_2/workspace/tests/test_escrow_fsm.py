"""Falsification tests for the escrow milestone finite state machine."""

from collections.abc import Callable
from typing import Final

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError, PositiveInt

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

_EXPECTED_ERRORS: Final[tuple[type[BaseException], ...]] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _assert_ledger_invariants(
    ledger: EscrowLedger,
    principal_cents: PositiveInt,
) -> None:
    assert ledger.principal_cents == principal_cents
    total_cents = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total_cents == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _expect_rejected(fn: Callable[[], EscrowLedger]) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        fn()


def _draw_valid_event(
    data: st.DataObject,
    ledger: EscrowLedger,
    event_id: str,
) -> EscrowEvent:
    if ledger.state == EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action == ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


def _verify_duplicate_noop(
    ledger: EscrowLedger,
    seen_event_id: str,
    action: ActionKind,
    amount_cents: int,
) -> None:
    dup_event = EscrowEvent(
        event_id=seen_event_id,
        action=action,
        amount_cents=amount_cents,
    )
    assert apply_escrow_event(ledger, dup_event) == ledger


def _verify_invalid_funded_transitions(
    funded: EscrowLedger,
    unseen_id: str,
) -> None:
    _expect_rejected(
        lambda: apply_escrow_event(
            funded,
            EscrowEvent(event_id=unseen_id, action=ActionKind.RELEASE, amount_cents=0),
        )
    )
    _expect_rejected(
        lambda: apply_escrow_event(
            funded,
            EscrowEvent(
                event_id=unseen_id,
                action=ActionKind.REFUND,
                amount_cents=funded.held_cents + 1,
            ),
        )
    )
    _expect_rejected(
        lambda: apply_escrow_event(
            funded,
            EscrowEvent(event_id=unseen_id, action=ActionKind.FREEZE, amount_cents=1),
        )
    )
    _expect_rejected(
        lambda: apply_escrow_event(
            funded,
            EscrowEvent(event_id=unseen_id, action=ActionKind.UNFREEZE, amount_cents=0),
        )
    )


def _verify_invalid_frozen_and_closed_transitions(
    frozen: EscrowLedger,
    closed: EscrowLedger,
    unseen_id: str,
) -> None:
    _expect_rejected(
        lambda: apply_escrow_event(
            frozen,
            EscrowEvent(event_id=unseen_id, action=ActionKind.RELEASE, amount_cents=1),
        )
    )
    _expect_rejected(
        lambda: apply_escrow_event(
            frozen,
            EscrowEvent(event_id=unseen_id, action=ActionKind.REFUND, amount_cents=1),
        )
    )
    _expect_rejected(
        lambda: apply_escrow_event(
            frozen,
            EscrowEvent(event_id=unseen_id, action=ActionKind.UNFREEZE, amount_cents=1),
        )
    )
    _expect_rejected(
        lambda: apply_escrow_event(
            closed,
            EscrowEvent(event_id=unseen_id, action=ActionKind.FREEZE, amount_cents=0),
        )
    )


@given(data=st.data())
def test_escrow_conserves_principal(data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed-state invariants."""
    principal_cents = data.draw(st.integers(min_value=1, max_value=1_000_000))
    initial = open_escrow(principal_cents)
    _assert_ledger_invariants(initial, principal_cents)
    assert initial.state == EscrowState.FUNDED
    assert initial.held_cents == principal_cents

    ledger: EscrowLedger = initial
    step_count = data.draw(st.integers(min_value=1, max_value=20))
    events: list[EscrowEvent] = []
    for idx in range(step_count):
        event = _draw_valid_event(data, ledger, f"evt-{idx}")
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
        if ledger.state == EscrowState.CLOSED:
            break

    replayed = replay_escrow_batch(principal_cents, tuple(events))
    assert replayed == ledger
    _assert_ledger_invariants(replayed, principal_cents)


@given(data=st.data())
def test_duplicate_event_idempotency(data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid transitions or amounts raise."""
    principal_cents = data.draw(st.integers(min_value=2, max_value=100_000))
    partial_release = data.draw(st.integers(min_value=1, max_value=principal_cents - 1))
    dup_action = data.draw(st.sampled_from(tuple(ActionKind)))
    dup_amount = data.draw(st.integers(min_value=0, max_value=principal_cents))

    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=partial_release)
    funded = apply_escrow_event(open_escrow(principal_cents), e1)
    _verify_duplicate_noop(funded, "e1", dup_action, dup_amount)
    _verify_invalid_funded_transitions(funded, "unseen-funded")

    e2 = EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(funded, e2)
    _verify_duplicate_noop(frozen, "e1", dup_action, dup_amount)
    _verify_duplicate_noop(frozen, "e2", dup_action, dup_amount)

    e3 = EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0)
    unfrozen = apply_escrow_event(frozen, e3)
    e4 = EscrowEvent(
        event_id="e4",
        action=ActionKind.REFUND,
        amount_cents=unfrozen.held_cents,
    )
    closed = apply_escrow_event(unfrozen, e4)
    _verify_duplicate_noop(closed, "e4", dup_action, dup_amount)
    _verify_invalid_frozen_and_closed_transitions(frozen, closed, "unseen-terminal")

    batch = (e1, e1, e2, e2, e3, e4, e4)
    assert replay_escrow_batch(principal_cents, batch) == closed
