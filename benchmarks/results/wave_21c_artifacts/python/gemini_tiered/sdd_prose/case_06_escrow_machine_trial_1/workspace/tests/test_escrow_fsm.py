"""Unit tests for escrow_fsm covering contracts, transitions, idempotency, and batch replay."""

from typing import Any

import pytest
from pydantic import ValidationError

from escrow_fsm import (
    ActionKind,
    EscrowEvent,
    EscrowLedger,
    EscrowState,
    apply_escrow_event,
    open_escrow,
    replay_escrow_batch,
)


# ---------------------------------------------------------------------------
# REQ-01 & REQ-02: Contracts & Data Validation
# ---------------------------------------------------------------------------


def test_escrow_event_validation_rejects_invalid_fields() -> None:
    with pytest.raises(ValidationError):
        EscrowEvent(event_id="", action=ActionKind.FREEZE)

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action="unknown")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)

    for invalid_amount in (True, False, 10.0, "10"):
        bad_amount: Any = invalid_amount
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=bad_amount)

    with pytest.raises(ValidationError):
        EscrowEvent(
            event_id="e1",
            action=ActionKind.FREEZE,
            unexpected_field=123,  # type: ignore[call-arg]
        )


def test_escrow_ledger_validation_and_invariants() -> None:
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=0,
            held_cents=0,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.CLOSED,
        )

    for invalid_cent in (True, False, 100.0, "100"):
        bad_cent: Any = invalid_cent
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=bad_cent,
                held_cents=100,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )

    # Conservation violation
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=100,
            held_cents=50,
            released_cents=25,
            refunded_cents=10,
            state=EscrowState.FUNDED,
        )

    # CLOSED with held_cents > 0
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=100,
            held_cents=100,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.CLOSED,
        )

    # Non-CLOSED with held_cents == 0
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=100,
            held_cents=0,
            released_cents=100,
            refunded_cents=0,
            state=EscrowState.FUNDED,
        )

    # Extra fields forbidden
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=100,
            held_cents=100,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.FUNDED,
            unexpected_field=123,  # type: ignore[call-arg]
        )

    # Frozen immutability
    ledger = open_escrow(100)
    with pytest.raises(ValidationError):
        ledger.held_cents = 50  # type: ignore[misc]

    event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
    with pytest.raises(ValidationError):
        event.amount_cents = 10  # type: ignore[misc]


# ---------------------------------------------------------------------------
# REQ-03 & REQ-04: Opening an Escrow
# ---------------------------------------------------------------------------


def test_open_escrow_valid() -> None:
    ledger = open_escrow(10000)
    assert ledger.principal_cents == 10000
    assert ledger.held_cents == 10000
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()


@pytest.mark.parametrize("invalid_principal", [0, -500, True, False, 100.0, "100"])
def test_open_escrow_invalid_principal(invalid_principal: Any) -> None:
    with pytest.raises(ValueError):
        open_escrow(invalid_principal)


# ---------------------------------------------------------------------------
# REQ-07..REQ-14: Valid Transitions & Immutability
# ---------------------------------------------------------------------------


def test_partial_release_and_remaining_refund_closes_escrow() -> None:
    initial = open_escrow(1000)
    after_release = apply_escrow_event(
        initial,
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=600),
    )
    assert after_release is not initial
    assert initial.held_cents == 1000
    assert initial.applied_event_ids == ()

    assert after_release.held_cents == 400
    assert after_release.released_cents == 600
    assert after_release.refunded_cents == 0
    assert after_release.state == EscrowState.FUNDED
    assert after_release.applied_event_ids == ("e1",)

    after_refund = apply_escrow_event(
        after_release,
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=400),
    )
    assert after_refund.held_cents == 0
    assert after_refund.released_cents == 600
    assert after_refund.refunded_cents == 400
    assert after_refund.state == EscrowState.CLOSED
    assert after_refund.applied_event_ids == ("e1", "e2")


def test_full_release_and_full_refund_close_escrow() -> None:
    released = apply_escrow_event(
        open_escrow(500),
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=500),
    )
    assert released.state == EscrowState.CLOSED
    assert released.held_cents == 0
    assert released.released_cents == 500

    refunded = apply_escrow_event(
        open_escrow(500),
        EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=500),
    )
    assert refunded.state == EscrowState.CLOSED
    assert refunded.held_cents == 0
    assert refunded.refunded_cents == 500


def test_freeze_and_unfreeze_round_trip() -> None:
    funded = open_escrow(500)
    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
    )
    assert frozen.state == EscrowState.FROZEN
    assert frozen.held_cents == 500
    assert frozen.applied_event_ids == ("f1",)

    unfrozen = apply_escrow_event(
        frozen,
        EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
    )
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.held_cents == 500
    assert unfrozen.applied_event_ids == ("f1", "u1")


# ---------------------------------------------------------------------------
# REQ-05, REQ-06, REQ-08, REQ-10, REQ-13: Idempotency & Error Edge Cases
# ---------------------------------------------------------------------------


def test_idempotent_duplicate_event_ids_across_all_states() -> None:
    # FUNDED duplicate
    funded_after_r1 = apply_escrow_event(
        open_escrow(1000),
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    dup_funded = apply_escrow_event(
        funded_after_r1,
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    assert dup_funded is funded_after_r1

    # FROZEN duplicate
    frozen = apply_escrow_event(
        funded_after_r1,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
    )
    dup_frozen = apply_escrow_event(
        frozen,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
    )
    assert dup_frozen is frozen

    # CLOSED duplicate (even of an earlier event)
    unfrozen = apply_escrow_event(
        frozen,
        EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE),
    )
    closed = apply_escrow_event(
        unfrozen,
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=800),
    )
    assert closed.state == EscrowState.CLOSED
    dup_closed = apply_escrow_event(
        closed,
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    assert dup_closed is closed


@pytest.mark.parametrize("action", list(ActionKind))
def test_unseen_event_rejected_when_closed(action: ActionKind) -> None:
    closed = apply_escrow_event(
        open_escrow(100),
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=100),
    )
    amount = 10 if action in (ActionKind.RELEASE, ActionKind.REFUND) else 0
    with pytest.raises(ValueError):
        apply_escrow_event(
            closed,
            EscrowEvent(event_id="unseen", action=action, amount_cents=amount),
        )


def test_invalid_freeze_and_unfreeze_transitions() -> None:
    funded = open_escrow(500)
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=100),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
        )

    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
    )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="f2", action=ActionKind.FREEZE),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=50),
        )
    for action in (ActionKind.RELEASE, ActionKind.REFUND):
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id=f"bad-{action}", action=action, amount_cents=100),
            )


def test_invalid_release_or_refund_amounts() -> None:
    funded = open_escrow(500)
    for action in (ActionKind.RELEASE, ActionKind.REFUND):
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id=f"zero-{action}", action=action, amount_cents=0),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id=f"over-{action}", action=action, amount_cents=501),
            )


# ---------------------------------------------------------------------------
# REQ-15, REQ-16, REQ-17: Batch Reconciliation
# ---------------------------------------------------------------------------


def test_replay_escrow_batch_empty() -> None:
    ledger = replay_escrow_batch(1500, ())
    assert ledger == open_escrow(1500)


def test_replay_escrow_batch_mixed_with_duplicates() -> None:
    events = (
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
        EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE),
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=1000),
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=1000),
        EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=1500),
        EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=1500),
    )
    result = replay_escrow_batch(2500, events)
    assert result.principal_cents == 2500
    assert result.held_cents == 0
    assert result.released_cents == 1000
    assert result.refunded_cents == 1500
    assert result.state == EscrowState.CLOSED
    assert result.applied_event_ids == ("f1", "u1", "r1", "rf1")


def test_replay_escrow_batch_fail_fast() -> None:
    with pytest.raises(ValueError):
        replay_escrow_batch(0, ())

    bad_events = (
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
        EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=900),
    )
    with pytest.raises(ValueError):
        replay_escrow_batch(1000, bad_events)
