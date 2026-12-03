"""Unit tests for the escrow_fsm package."""

from typing import Any

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def _assert_conserved(ledger: EscrowLedger) -> None:
    assert (
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents
        == ledger.principal_cents
    )


def test_open_escrow_valid() -> None:
    ledger = open_escrow(10000)
    assert ledger.principal_cents == 10000
    assert ledger.held_cents == 10000
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()
    _assert_conserved(ledger)


@pytest.mark.parametrize("bad_principal", [0, -50, True, False, 10.5, "100"])
def test_open_escrow_rejects_invalid_principal(bad_principal: Any) -> None:
    with pytest.raises(ValueError):
        open_escrow(bad_principal)


def test_contract_schema_containment_and_immutability() -> None:
    with pytest.raises(ValidationError):
        EscrowEvent.model_validate(
            {"event_id": "e1", "action": "release", "amount_cents": 10, "extra": 1}
        )

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="", action=ActionKind.FREEZE)

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)

    with pytest.raises(ValidationError):
        EscrowLedger.model_validate(
            {
                "principal_cents": 0,
                "held_cents": 0,
                "released_cents": 0,
                "refunded_cents": 0,
                "state": "funded",
            }
        )

    with pytest.raises(ValidationError):
        EscrowLedger.model_validate(
            {
                "principal_cents": 100,
                "held_cents": 100,
                "released_cents": 0,
                "refunded_cents": 0,
                "state": "funded",
                "unexpected": True,
            }
        )

    event = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=50)
    ledger = open_escrow(100)
    with pytest.raises(ValidationError):
        event.amount_cents = 10  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ledger.held_cents = 0  # type: ignore[misc]


def test_idempotency_across_all_states_and_closed_guard() -> None:
    ledger = open_escrow(1000)
    rel = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)
    ledger = apply_escrow_event(ledger, rel)

    # Duplicate in FUNDED
    assert apply_escrow_event(ledger, rel) == ledger

    # Duplicate in FROZEN
    frz = EscrowEvent(event_id="f1", action=ActionKind.FREEZE)
    frozen = apply_escrow_event(ledger, frz)
    assert apply_escrow_event(frozen, frz) == frozen
    assert apply_escrow_event(frozen, rel) == frozen

    # Unfreeze and close
    unfrz = EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE)
    unfrozen = apply_escrow_event(frozen, unfrz)
    ref = EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)
    closed = apply_escrow_event(unfrozen, ref)
    assert closed.state == EscrowState.CLOSED

    # Duplicate in CLOSED returns unchanged
    assert apply_escrow_event(closed, ref) == closed
    assert apply_escrow_event(closed, rel) == closed

    # Unseen event in CLOSED raises ValueError
    unseen = EscrowEvent(event_id="e99", action=ActionKind.FREEZE)
    with pytest.raises(ValueError):
        apply_escrow_event(closed, unseen)


def test_freeze_and_unfreeze_lifecycle_and_errors() -> None:
    ledger = open_escrow(500)

    # Non-zero freeze rejected
    with pytest.raises(ValueError):
        apply_escrow_event(
            ledger, EscrowEvent(event_id="f_bad", action=ActionKind.FREEZE, amount_cents=100)
        )

    # Unfreeze while FUNDED rejected
    with pytest.raises(ValueError):
        apply_escrow_event(
            ledger, EscrowEvent(event_id="u_bad", action=ActionKind.UNFREEZE)
        )

    frozen = apply_escrow_event(
        ledger, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)
    )
    assert frozen.state == EscrowState.FROZEN
    assert frozen.applied_event_ids == ("f1",)
    _assert_conserved(frozen)

    # Freeze while FROZEN rejected
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="f2", action=ActionKind.FREEZE)
        )

    # Non-zero unfreeze rejected
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="u_bad2", action=ActionKind.UNFREEZE, amount_cents=1)
        )

    # Release / Refund while FROZEN rejected
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=100)
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=100)
        )

    unfrozen = apply_escrow_event(
        frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)
    )
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.applied_event_ids == ("f1", "u1")
    _assert_conserved(unfrozen)


def test_partial_and_full_settlement_and_errors() -> None:
    ledger = open_escrow(1000)

    # Zero or over-release rejected
    with pytest.raises(ValueError):
        apply_escrow_event(
            ledger, EscrowEvent(event_id="r0", action=ActionKind.RELEASE, amount_cents=0)
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            ledger, EscrowEvent(event_id="r_over", action=ActionKind.RELEASE, amount_cents=1001)
        )

    # Partial release
    after_rel = apply_escrow_event(
        ledger, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)
    )
    assert after_rel.held_cents == 600
    assert after_rel.released_cents == 400
    assert after_rel.refunded_cents == 0
    assert after_rel.state == EscrowState.FUNDED
    assert after_rel.applied_event_ids == ("e1",)
    _assert_conserved(after_rel)

    # Over-refund against remaining held_cents rejected
    with pytest.raises(ValueError):
        apply_escrow_event(
            after_rel, EscrowEvent(event_id="rf_over", action=ActionKind.REFUND, amount_cents=601)
        )

    # Remaining refund closes escrow
    closed = apply_escrow_event(
        after_rel, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)
    )
    assert closed.held_cents == 0
    assert closed.released_cents == 400
    assert closed.refunded_cents == 600
    assert closed.state == EscrowState.CLOSED
    assert closed.applied_event_ids == ("e1", "e2")
    _assert_conserved(closed)


def test_replay_escrow_batch() -> None:
    # Empty events tuple
    initial = replay_escrow_batch(1000, ())
    assert initial == open_escrow(1000)

    events = (
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=400),
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=400),
        EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=600),
    )
    final = replay_escrow_batch(1000, events)
    assert final.state == EscrowState.CLOSED
    assert final.held_cents == 0
    assert final.released_cents == 400
    assert final.refunded_cents == 600
    assert final.applied_event_ids == ("f1", "u1", "r1", "rf1")
    _assert_conserved(final)

    # Invalid batch propagates ValueError
    bad_events = (
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=600),
        EscrowEvent(event_id="r2", action=ActionKind.RELEASE, amount_cents=500),
    )
    with pytest.raises(ValueError):
        replay_escrow_batch(1000, bad_events)
