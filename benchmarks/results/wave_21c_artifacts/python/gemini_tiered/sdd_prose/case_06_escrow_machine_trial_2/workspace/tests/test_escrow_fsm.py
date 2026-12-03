"""Unit tests for the escrow_fsm package covering REQ-01 through REQ-18."""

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


def test_enum_values() -> None:
    assert EscrowState.FUNDED == "funded"
    assert EscrowState.FROZEN == "frozen"
    assert EscrowState.CLOSED == "closed"
    assert ActionKind.RELEASE == "release"
    assert ActionKind.REFUND == "refund"
    assert ActionKind.FREEZE == "freeze"
    assert ActionKind.UNFREEZE == "unfreeze"


def test_escrow_event_defaults_and_immutability() -> None:
    event = EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE)
    assert event.amount_cents == 0
    with pytest.raises(ValidationError):
        event.amount_cents = 100  # type: ignore[misc]


@pytest.mark.parametrize(
    "payload",
    [
        {"event_id": "", "action": "freeze"},
        {"event_id": "   ", "action": "freeze"},
        {"event_id": "ev-1", "action": "freeze", "amount_cents": -1},
        {"event_id": "ev-1", "action": "release", "amount_cents": 100.0},
        {"event_id": "ev-1", "action": "release", "amount_cents": True},
        {"event_id": "ev-1", "action": "release", "amount_cents": "100"},
        {"event_id": "ev-1", "action": "freeze", "extra_field": 1},
    ],
)
def test_escrow_event_rejects_invalid_inputs(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EscrowEvent.model_validate(payload)


def test_escrow_ledger_immutability_and_invariants() -> None:
    ledger = open_escrow(1_000)
    with pytest.raises(ValidationError):
        ledger.held_cents = 0  # type: ignore[misc]

    with pytest.raises(ValidationError):
        EscrowLedger.model_validate(
            {
                "principal_cents": 1_000,
                "held_cents": 1_000,
                "released_cents": 0,
                "refunded_cents": 0,
                "state": "funded",
                "unexpected": 123,
            }
        )

    # Conservation violation
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=1_000,
            held_cents=500,
            released_cents=400,
            refunded_cents=0,
            state=EscrowState.FUNDED,
        )

    # Closure invariant violations
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=1_000,
            held_cents=100,
            released_cents=900,
            refunded_cents=0,
            state=EscrowState.CLOSED,
        )

    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=1_000,
            held_cents=0,
            released_cents=1_000,
            refunded_cents=0,
            state=EscrowState.FUNDED,
        )

    # Non-int cent fields
    with pytest.raises(ValidationError):
        EscrowLedger.model_validate(
            {
                "principal_cents": 1_000.0,
                "held_cents": 1_000,
                "released_cents": 0,
                "refunded_cents": 0,
                "state": "funded",
            }
        )

    with pytest.raises(ValidationError):
        EscrowLedger.model_validate(
            {
                "principal_cents": True,
                "held_cents": 1,
                "released_cents": 0,
                "refunded_cents": 0,
                "state": "funded",
            }
        )


def test_open_escrow_valid_and_invalid() -> None:
    ledger = open_escrow(10_000)
    assert ledger.principal_cents == 10_000
    assert ledger.held_cents == 10_000
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()

    for invalid in (0, -500, True, False, 100.0):
        with pytest.raises(ValueError):
            open_escrow(invalid)  # type: ignore[arg-type]


def test_partial_release_and_final_refund_closes_escrow() -> None:
    initial = open_escrow(10_000)
    after_release = apply_escrow_event(
        initial,
        EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=4_000),
    )
    # Input immutability
    assert initial.held_cents == 10_000
    assert initial.applied_event_ids == ()

    assert after_release.held_cents == 6_000
    assert after_release.released_cents == 4_000
    assert after_release.refunded_cents == 0
    assert after_release.state == EscrowState.FUNDED
    assert after_release.applied_event_ids == ("ev-1",)

    after_refund = apply_escrow_event(
        after_release,
        EscrowEvent(event_id="ev-2", action=ActionKind.REFUND, amount_cents=6_000),
    )
    assert after_refund.held_cents == 0
    assert after_refund.released_cents == 4_000
    assert after_refund.refunded_cents == 6_000
    assert after_refund.state == EscrowState.CLOSED
    assert after_refund.applied_event_ids == ("ev-1", "ev-2")


def test_full_release_closes_escrow() -> None:
    ledger = open_escrow(2_500)
    closed = apply_escrow_event(
        ledger,
        EscrowEvent(event_id="rel-all", action=ActionKind.RELEASE, amount_cents=2_500),
    )
    assert closed.held_cents == 0
    assert closed.released_cents == 2_500
    assert closed.state == EscrowState.CLOSED


def test_freeze_and_unfreeze_cycle() -> None:
    funded = open_escrow(5_000)
    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f-1", action=ActionKind.FREEZE, amount_cents=0),
    )
    assert frozen.state == EscrowState.FROZEN
    assert frozen.held_cents == 5_000
    assert frozen.applied_event_ids == ("f-1",)

    unfrozen = apply_escrow_event(
        frozen,
        EscrowEvent(event_id="u-1", action=ActionKind.UNFREEZE, amount_cents=0),
    )
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.held_cents == 5_000
    assert unfrozen.applied_event_ids == ("f-1", "u-1")


def test_reject_invalid_amounts_and_disallowed_transitions() -> None:
    funded = open_escrow(5_000)
    frozen = apply_escrow_event(funded, EscrowEvent(event_id="f-1", action=ActionKind.FREEZE))
    closed = apply_escrow_event(
        funded, EscrowEvent(event_id="c-1", action=ActionKind.RELEASE, amount_cents=5_000)
    )

    # Non-zero amount on FREEZE / UNFREEZE
    with pytest.raises(ValueError):
        apply_escrow_event(funded, EscrowEvent(event_id="f-nz", action=ActionKind.FREEZE, amount_cents=1))
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="u-nz", action=ActionKind.UNFREEZE, amount_cents=1))

    # Out-of-bounds RELEASE / REFUND
    for action in (ActionKind.RELEASE, ActionKind.REFUND):
        with pytest.raises(ValueError):
            apply_escrow_event(funded, EscrowEvent(event_id="z", action=action, amount_cents=0))
        with pytest.raises(ValueError):
            apply_escrow_event(funded, EscrowEvent(event_id="over", action=action, amount_cents=5_001))

    # Disbursement while FROZEN
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="rel-f", action=ActionKind.RELEASE, amount_cents=1_000))
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="ref-f", action=ActionKind.REFUND, amount_cents=1_000))

    # FREEZE while FROZEN, UNFREEZE while FUNDED
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="f-2", action=ActionKind.FREEZE))
    with pytest.raises(ValueError):
        apply_escrow_event(funded, EscrowEvent(event_id="u-2", action=ActionKind.UNFREEZE))

    # Unseen event in CLOSED state
    for action in (ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE, ActionKind.UNFREEZE):
        with pytest.raises(ValueError):
            apply_escrow_event(closed, EscrowEvent(event_id=f"closed-{action}", action=action, amount_cents=0))


def test_idempotency_across_all_states() -> None:
    funded = apply_escrow_event(
        open_escrow(5_000),
        EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=1_000),
    )
    # Duplicate in FUNDED even with different action/amount
    assert apply_escrow_event(
        funded, EscrowEvent(event_id="ev-1", action=ActionKind.REFUND, amount_cents=999)
    ) == funded

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="f-1", action=ActionKind.FREEZE))
    # Duplicate in FROZEN
    assert apply_escrow_event(
        frozen, EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=500)
    ) == frozen
    assert apply_escrow_event(
        frozen, EscrowEvent(event_id="f-1", action=ActionKind.FREEZE, amount_cents=0)
    ) == frozen

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u-1", action=ActionKind.UNFREEZE))
    closed = apply_escrow_event(
        unfrozen, EscrowEvent(event_id="ev-2", action=ActionKind.REFUND, amount_cents=4_000)
    )
    # Duplicate in CLOSED
    assert apply_escrow_event(
        closed, EscrowEvent(event_id="ev-2", action=ActionKind.RELEASE, amount_cents=1)
    ) == closed
    assert closed.applied_event_ids == ("ev-1", "f-1", "u-1", "ev-2")


def test_replay_escrow_batch() -> None:
    empty_ledger = replay_escrow_batch(3_000, ())
    assert empty_ledger == open_escrow(3_000)

    events = (
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=3_000),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=3_000),
        EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7_000),
        EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7_000),
    )
    reconciled = replay_escrow_batch(10_000, events)
    assert reconciled.held_cents == 0
    assert reconciled.released_cents == 3_000
    assert reconciled.refunded_cents == 7_000
    assert reconciled.state == EscrowState.CLOSED
    assert reconciled.applied_event_ids == ("e1", "e2", "e3", "e4")

    with pytest.raises(ValueError):
        replay_escrow_batch(0, ())

    with pytest.raises(ValueError):
        replay_escrow_batch(
            1_000,
            (
                EscrowEvent(event_id="e1", action=ActionKind.FREEZE),
                EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=500),
            ),
        )
