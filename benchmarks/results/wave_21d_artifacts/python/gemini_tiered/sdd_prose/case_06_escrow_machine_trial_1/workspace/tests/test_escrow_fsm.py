"""Unit tests for escrow_fsm contracts, transitions, idempotency, and batch reconciliation."""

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
    assert EscrowState.FUNDED.value == "funded"
    assert EscrowState.FROZEN.value == "frozen"
    assert EscrowState.CLOSED.value == "closed"
    assert ActionKind.RELEASE.value == "release"
    assert ActionKind.REFUND.value == "refund"
    assert ActionKind.FREEZE.value == "freeze"
    assert ActionKind.UNFREEZE.value == "unfreeze"


def test_escrow_event_defaults_and_immutability() -> None:
    event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
    assert event.amount_cents == 0
    with pytest.raises(ValidationError):
        event.amount_cents = 10  # type: ignore[misc]


@pytest.mark.parametrize(
    "payload",
    [
        {"event_id": "e1", "action": "freeze", "amount_cents": -1},
        {"event_id": "e1", "action": "release", "amount_cents": True},
        {"event_id": "e1", "action": "release", "amount_cents": False},
        {"event_id": "e1", "action": "release", "amount_cents": 10.5},
        {"event_id": "e1", "action": "release", "amount_cents": "10"},
        {"event_id": "", "action": "freeze"},
        {"event_id": "   ", "action": "freeze"},
        {"event_id": "e1", "action": "freeze", "unknown": 1},
    ],
)
def test_escrow_event_rejects_invalid_inputs(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EscrowEvent.model_validate(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {
            "principal_cents": 0,
            "held_cents": 0,
            "released_cents": 0,
            "refunded_cents": 0,
            "state": "closed",
        },
        {
            "principal_cents": 100,
            "held_cents": 50,
            "released_cents": 25,
            "refunded_cents": 0,
            "state": "funded",
        },
        {
            "principal_cents": 100,
            "held_cents": 50,
            "released_cents": 50,
            "refunded_cents": 0,
            "state": "closed",
        },
        {
            "principal_cents": 100,
            "held_cents": 0,
            "released_cents": 100,
            "refunded_cents": 0,
            "state": "funded",
        },
        {
            "principal_cents": 100,
            "held_cents": 0,
            "released_cents": 100,
            "refunded_cents": 0,
            "state": "frozen",
        },
        {
            "principal_cents": True,
            "held_cents": 1,
            "released_cents": 0,
            "refunded_cents": 0,
            "state": "funded",
        },
        {
            "principal_cents": 100.0,
            "held_cents": 100,
            "released_cents": 0,
            "refunded_cents": 0,
            "state": "funded",
        },
        {
            "principal_cents": 100,
            "held_cents": 100,
            "released_cents": 0,
            "refunded_cents": 0,
            "state": "funded",
            "extra_field": "bad",
        },
    ],
)
def test_escrow_ledger_rejects_invalid_invariants_and_fields(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        EscrowLedger.model_validate(payload)


def test_escrow_ledger_immutability() -> None:
    ledger = open_escrow(100)
    with pytest.raises(ValidationError):
        ledger.held_cents = 50  # type: ignore[misc]


@pytest.mark.parametrize("principal", [1, 10000])
def test_open_escrow_valid(principal: int) -> None:
    ledger = open_escrow(principal)
    assert ledger.principal_cents == principal
    assert ledger.held_cents == principal
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()


@pytest.mark.parametrize("bad_principal", [0, -500, True, False, 10.0, "100"])
def test_open_escrow_rejects_invalid_principal(bad_principal: object) -> None:
    with pytest.raises(ValueError):
        open_escrow(bad_principal)  # type: ignore[arg-type]


def test_partial_release_and_full_refund_closes_escrow() -> None:
    initial = open_escrow(1000)
    after_release = apply_escrow_event(
        initial,
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400),
    )
    assert initial.held_cents == 1000
    assert initial.applied_event_ids == ()

    assert after_release.held_cents == 600
    assert after_release.released_cents == 400
    assert after_release.refunded_cents == 0
    assert after_release.state == EscrowState.FUNDED
    assert after_release.applied_event_ids == ("e1",)
    assert (
        after_release.held_cents
        + after_release.released_cents
        + after_release.refunded_cents
        == 1000
    )

    after_refund = apply_escrow_event(
        after_release,
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600),
    )
    assert after_refund.held_cents == 0
    assert after_refund.released_cents == 400
    assert after_refund.refunded_cents == 600
    assert after_refund.state == EscrowState.CLOSED
    assert after_refund.applied_event_ids == ("e1", "e2")


def test_full_release_closes_escrow() -> None:
    ledger = open_escrow(500)
    closed = apply_escrow_event(
        ledger,
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=500),
    )
    assert closed.held_cents == 0
    assert closed.released_cents == 500
    assert closed.refunded_cents == 0
    assert closed.state == EscrowState.CLOSED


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


def test_invalid_freeze_and_unfreeze_transitions() -> None:
    funded = open_escrow(500)
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=10),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
        )

    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
    )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="f2", action=ActionKind.FREEZE, amount_cents=0),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=5),
        )


def test_invalid_release_and_refund_transitions() -> None:
    funded = open_escrow(500)
    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
    )
    for action in (ActionKind.RELEASE, ActionKind.REFUND):
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="x1", action=action, amount_cents=100),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="x2", action=action, amount_cents=0),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="x3", action=action, amount_cents=501),
            )


def test_idempotency_across_all_states_and_closed_guard() -> None:
    funded = apply_escrow_event(
        open_escrow(1000),
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    dup_funded = apply_escrow_event(
        funded,
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    assert dup_funded == funded

    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
    )
    dup_frozen = apply_escrow_event(
        frozen,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
    )
    assert dup_frozen == frozen

    unfrozen = apply_escrow_event(
        frozen,
        EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
    )
    closed = apply_escrow_event(
        unfrozen,
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=800),
    )
    assert closed.state == EscrowState.CLOSED

    dup_closed = apply_escrow_event(
        closed,
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=800),
    )
    assert dup_closed == closed

    for action in ActionKind:
        with pytest.raises(ValueError):
            apply_escrow_event(
                closed,
                EscrowEvent(event_id="unseen", action=action, amount_cents=0),
            )


def test_replay_escrow_batch_empty_and_mixed_with_duplicates() -> None:
    empty_ledger = replay_escrow_batch(1000, ())
    assert empty_ledger == open_escrow(1000)

    events = (
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=300),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=300),
        EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=700),
        EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=700),
    )
    result = replay_escrow_batch(1000, events)
    assert result.state == EscrowState.CLOSED
    assert result.held_cents == 0
    assert result.released_cents == 300
    assert result.refunded_cents == 700
    assert result.applied_event_ids == ("e1", "e2", "e3", "e4")


def test_replay_escrow_batch_propagates_errors() -> None:
    with pytest.raises(ValueError):
        replay_escrow_batch(0, ())

    with pytest.raises(ValueError):
        replay_escrow_batch(
            500,
            (
                EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
                EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=100),
            ),
        )
