"""Falsification and invariant tests for the escrow milestone state machine."""

from typing import Final

import icontract
import pytest
from hypothesis import given, strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import BudgetExceededError

_EXPECTED_ERRORS: Final[tuple[type[Exception], ...]] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _assert_ledger_invariants(ledger: EscrowLedger, principal_cents: int) -> None:
    """Assert principal conservation and closed-state zero-held invariant."""
    assert ledger.principal_cents == principal_cents
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _assert_invalid_event_rejected(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Assert that applying an invalid event raises a domain or contract error."""
    with pytest.raises(_EXPECTED_ERRORS):
        apply_escrow_event(ledger, event)


def _assert_duplicate_idempotent(ledger: EscrowLedger, seen_id: str) -> None:
    """Assert that replaying an already-applied event_id returns the ledger unchanged."""
    for action in (ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE, ActionKind.UNFREEZE):
        dup = EscrowEvent(event_id=seen_id, action=action, amount_cents=0)
        assert apply_escrow_event(ledger, dup) == ledger


@given(
    principal_cents=st.integers(min_value=1, max_value=100_000),
    ops=st.lists(
        st.tuples(
            st.sampled_from((
                ActionKind.RELEASE,
                ActionKind.REFUND,
                ActionKind.FREEZE,
                ActionKind.UNFREEZE,
            )),
            st.integers(min_value=1, max_value=50_000),
        ),
        min_size=1,
        max_size=20,
    ),
)
def test_escrow_conserves_principal(
    principal_cents: int,
    ops: list[tuple[ActionKind, int]],
) -> None:
    """Verify principal conservation and closed-state invariants across reachable transitions."""
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger, principal_cents)
    events: list[EscrowEvent] = []
    for idx, (action, raw_amount) in enumerate(ops):
        if ledger.state == EscrowState.CLOSED:
            break
        if ledger.state == EscrowState.FROZEN:
            event = EscrowEvent(event_id=f"ev-{idx}", action=ActionKind.UNFREEZE, amount_cents=0)
        elif action in (ActionKind.FREEZE, ActionKind.UNFREEZE):
            event = EscrowEvent(event_id=f"ev-{idx}", action=ActionKind.FREEZE, amount_cents=0)
        else:
            amount = min(raw_amount, ledger.held_cents)
            event = EscrowEvent(event_id=f"ev-{idx}", action=action, amount_cents=amount)
        events.append(event)
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger, principal_cents)
    replayed = replay_escrow_batch(principal_cents, tuple(events))
    assert replayed == ledger
    _assert_ledger_invariants(replayed, principal_cents)


@given(
    principal_cents=st.integers(min_value=2, max_value=100_000),
    payout_ratio=st.integers(min_value=1, max_value=99),
)
def test_duplicate_event_idempotency(principal_cents: int, payout_ratio: int) -> None:
    """Verify duplicate event_ids are idempotent in any state while invalid transitions raise."""
    first_payout = max(1, (principal_cents * payout_ratio) // 100)
    if first_payout >= principal_cents:
        first_payout = principal_cents - 1
    funded = apply_escrow_event(
        open_escrow(principal_cents),
        EscrowEvent(event_id="ev-rel-1", action=ActionKind.RELEASE, amount_cents=first_payout),
    )
    assert funded.state.value == "funded"
    _assert_duplicate_idempotent(funded, "ev-rel-1")
    _assert_invalid_event_rejected(funded, EscrowEvent(event_id="bad-zero", action=ActionKind.RELEASE, amount_cents=0))
    _assert_invalid_event_rejected(funded, EscrowEvent(event_id="bad-over", action=ActionKind.REFUND, amount_cents=funded.held_cents + 1))
    _assert_invalid_event_rejected(funded, EscrowEvent(event_id="bad-frz-amt", action=ActionKind.FREEZE, amount_cents=1))
    _assert_invalid_event_rejected(funded, EscrowEvent(event_id="bad-unfrz", action=ActionKind.UNFREEZE, amount_cents=0))

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="ev-frz", action=ActionKind.FREEZE, amount_cents=0))
    assert frozen.state.value == "frozen"
    _assert_duplicate_idempotent(frozen, "ev-rel-1")
    _assert_duplicate_idempotent(frozen, "ev-frz")
    _assert_invalid_event_rejected(frozen, EscrowEvent(event_id="bad-frz-rel", action=ActionKind.RELEASE, amount_cents=1))
    _assert_invalid_event_rejected(frozen, EscrowEvent(event_id="bad-frz-ref", action=ActionKind.REFUND, amount_cents=1))
    _assert_invalid_event_rejected(frozen, EscrowEvent(event_id="bad-frz-unfrz-amt", action=ActionKind.UNFREEZE, amount_cents=1))

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="ev-unfrz", action=ActionKind.UNFREEZE, amount_cents=0))
    closed = apply_escrow_event(unfrozen, EscrowEvent(event_id="ev-close", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents))
    assert closed.state.value == "closed"
    _assert_duplicate_idempotent(closed, "ev-close")
    _assert_invalid_event_rejected(closed, EscrowEvent(event_id="bad-closed", action=ActionKind.FREEZE, amount_cents=0))

    batch = (
        EscrowEvent(event_id="ev-rel-1", action=ActionKind.RELEASE, amount_cents=first_payout),
        EscrowEvent(event_id="ev-rel-1", action=ActionKind.REFUND, amount_cents=1),
        EscrowEvent(event_id="ev-frz", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="ev-frz", action=ActionKind.RELEASE, amount_cents=1),
        EscrowEvent(event_id="ev-unfrz", action=ActionKind.UNFREEZE, amount_cents=0),
        EscrowEvent(event_id="ev-close", action=ActionKind.REFUND, amount_cents=unfrozen.held_cents),
        EscrowEvent(event_id="ev-close", action=ActionKind.FREEZE, amount_cents=0),
    )
    assert replay_escrow_batch(principal_cents, batch) == closed
