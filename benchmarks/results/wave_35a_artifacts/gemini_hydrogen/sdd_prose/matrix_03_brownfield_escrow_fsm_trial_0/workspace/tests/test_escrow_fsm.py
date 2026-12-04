"""Unit tests for the deterministic escrow FSM."""

from typing import Any

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def _assert_conserved(ledger: EscrowLedger) -> None:
    assert (
        ledger.principal_cents
        == ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    )


def test_enum_values() -> None:
    assert EscrowState.FUNDED.value == "funded"
    assert EscrowState.FROZEN.value == "frozen"
    assert EscrowState.CLOSED.value == "closed"
    assert ActionKind.RELEASE.value == "release"
    assert ActionKind.REFUND.value == "refund"
    assert ActionKind.FREEZE.value == "freeze"
    assert ActionKind.UNFREEZE.value == "unfreeze"


def test_contract_validation_and_immutability() -> None:
    event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
    assert event.amount_cents == 0
    with pytest.raises(ValidationError):
        event.amount_cents = 10  # type: ignore[misc]

    with pytest.raises(ValidationError):
        EscrowEvent.model_validate({"event_id": "", "action": "freeze"})

    with pytest.raises(ValidationError):
        EscrowEvent.model_validate({"event_id": "e1", "action": "freeze", "amount_cents": -1})

    with pytest.raises(ValidationError):
        EscrowEvent.model_validate({"event_id": "e1", "action": "freeze", "unexpected": 1})

    ledger = open_escrow(1000)
    with pytest.raises(ValidationError):
        ledger.held_cents = 0  # type: ignore[misc]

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
                "extra_field": True,
            }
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


@pytest.mark.parametrize("invalid_principal", [0, -500, True, False, 10.5, "100"])
def test_open_escrow_invalid(invalid_principal: Any) -> None:
    with pytest.raises(ValueError):
        open_escrow(invalid_principal)


def test_partial_release_then_full_refund_closes_escrow() -> None:
    ledger = open_escrow(1000)
    _assert_conserved(ledger)

    ledger = apply_escrow_event(
        ledger, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)
    )
    assert ledger.held_cents == 600
    assert ledger.released_cents == 400
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ("e1",)
    _assert_conserved(ledger)

    ledger = apply_escrow_event(
        ledger, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)
    )
    assert ledger.held_cents == 0
    assert ledger.released_cents == 400
    assert ledger.refunded_cents == 600
    assert ledger.state == EscrowState.CLOSED
    assert ledger.applied_event_ids == ("e1", "e2")
    _assert_conserved(ledger)


def test_immediate_full_release_and_full_refund() -> None:
    released = apply_escrow_event(
        open_escrow(500),
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=500),
    )
    assert released.state == EscrowState.CLOSED
    assert released.held_cents == 0
    assert released.released_cents == 500
    _assert_conserved(released)

    refunded = apply_escrow_event(
        open_escrow(500),
        EscrowEvent(event_id="f1", action=ActionKind.REFUND, amount_cents=500),
    )
    assert refunded.state == EscrowState.CLOSED
    assert refunded.held_cents == 0
    assert refunded.refunded_cents == 500
    _assert_conserved(refunded)


def test_freeze_and_unfreeze_lifecycle() -> None:
    ledger = open_escrow(500)
    frozen = apply_escrow_event(
        ledger, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)
    )
    assert frozen.state == EscrowState.FROZEN
    assert frozen.held_cents == 500
    assert frozen.applied_event_ids == ("f1",)
    _assert_conserved(frozen)

    unfrozen = apply_escrow_event(
        frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)
    )
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.held_cents == 500
    assert unfrozen.applied_event_ids == ("f1", "u1")
    _assert_conserved(unfrozen)


def test_illegal_transitions_raise_value_error() -> None:
    funded = open_escrow(500)
    frozen = apply_escrow_event(funded, EscrowEvent(event_id="f1", action=ActionKind.FREEZE))
    closed = apply_escrow_event(
        funded, EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=500)
    )

    # Release/refund while frozen
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="r2", action=ActionKind.RELEASE, amount_cents=100)
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=100)
        )

    # Duplicate freeze / unfreeze in wrong state
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="f2", action=ActionKind.FREEZE))
    with pytest.raises(ValueError):
        apply_escrow_event(funded, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE))

    # Non-zero amount on freeze/unfreeze
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded, EscrowEvent(event_id="f3", action=ActionKind.FREEZE, amount_cents=1)
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="u2", action=ActionKind.UNFREEZE, amount_cents=1)
        )

    # Zero or over-balance release/refund
    for bad_amt in (0, 501):
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id=f"rel_{bad_amt}", action=ActionKind.RELEASE, amount_cents=bad_amt),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id=f"ref_{bad_amt}", action=ActionKind.REFUND, amount_cents=bad_amt),
            )

    # Unseen event in closed state
    with pytest.raises(ValueError):
        apply_escrow_event(closed, EscrowEvent(event_id="e99", action=ActionKind.FREEZE))


def test_idempotency_in_all_states() -> None:
    funded = apply_escrow_event(
        open_escrow(1000),
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    assert apply_escrow_event(funded, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200)) == funded

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="f1", action=ActionKind.FREEZE))
    assert apply_escrow_event(frozen, EscrowEvent(event_id="f1", action=ActionKind.FREEZE)) == frozen
    assert apply_escrow_event(frozen, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200)) == frozen

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE))
    closed = apply_escrow_event(
        unfrozen,
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=800),
    )
    assert apply_escrow_event(closed, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=800)) == closed
    assert apply_escrow_event(closed, EscrowEvent(event_id="f1", action=ActionKind.FREEZE)) == closed


def test_replay_escrow_batch() -> None:
    empty_ledger = replay_escrow_batch(1000, ())
    assert empty_ledger == open_escrow(1000)

    events = (
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE),
        EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1000),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1000),
    )
    final_ledger = replay_escrow_batch(1000, events)
    assert final_ledger.held_cents == 0
    assert final_ledger.released_cents == 1000
    assert final_ledger.refunded_cents == 0
    assert final_ledger.state == EscrowState.CLOSED
    assert final_ledger.applied_event_ids == ("e1", "e2", "e3")
    _assert_conserved(final_ledger)

    with pytest.raises(ValueError):
        replay_escrow_batch(0, ())

    with pytest.raises(ValueError):
        replay_escrow_batch(
            500,
            (
                EscrowEvent(event_id="e1", action=ActionKind.FREEZE),
                EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=100),
            ),
        )
