"""Unit tests for the Escrow Finite State Machine (escrow_fsm)."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def test_contract_validation_and_immutability() -> None:
    event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
    assert event.amount_cents == 0

    with pytest.raises(ValidationError):
        event.amount_cents = 10  # type: ignore[misc]

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=-1)

    with pytest.raises(ValidationError):
        EscrowEvent.model_validate({"event_id": "e3", "action": "freeze", "unexpected": 123})

    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=0,
            held_cents=0,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.FUNDED,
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


def test_open_escrow_valid_and_invalid_principals() -> None:
    ledger = open_escrow(10000)
    assert ledger.principal_cents == 10000
    assert ledger.held_cents == 10000
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()

    for invalid in (0, -500, True, False):
        with pytest.raises(ValueError):
            open_escrow(invalid)


def test_partial_release_and_refund_leading_to_closure() -> None:
    ledger = open_escrow(1000)
    ledger = apply_escrow_event(ledger, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=600))
    assert ledger.held_cents == 400
    assert ledger.released_cents == 600
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ("e1",)
    assert ledger.held_cents + ledger.released_cents + ledger.refunded_cents == ledger.principal_cents

    ledger = apply_escrow_event(ledger, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=400))
    assert ledger.held_cents == 0
    assert ledger.released_cents == 600
    assert ledger.refunded_cents == 400
    assert ledger.state == EscrowState.CLOSED
    assert ledger.applied_event_ids == ("e1", "e2")
    assert ledger.held_cents + ledger.released_cents + ledger.refunded_cents == ledger.principal_cents


def test_freeze_and_unfreeze_lifecycle_and_errors() -> None:
    ledger = open_escrow(500)
    frozen = apply_escrow_event(ledger, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0))
    assert frozen.state == EscrowState.FROZEN
    assert frozen.applied_event_ids == ("f1",)

    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=100))
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="r2", action=ActionKind.REFUND, amount_cents=100))
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="f2", action=ActionKind.FREEZE, amount_cents=0))
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="u_bad", action=ActionKind.UNFREEZE, amount_cents=50))

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0))
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.applied_event_ids == ("f1", "u1")

    with pytest.raises(ValueError):
        apply_escrow_event(unfrozen, EscrowEvent(event_id="u2", action=ActionKind.UNFREEZE, amount_cents=0))
    with pytest.raises(ValueError):
        apply_escrow_event(unfrozen, EscrowEvent(event_id="f_bad", action=ActionKind.FREEZE, amount_cents=50))


def test_idempotency_and_closed_state_rejection() -> None:
    funded = apply_escrow_event(open_escrow(500), EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=100))
    assert apply_escrow_event(funded, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=100)) == funded

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0))
    assert apply_escrow_event(frozen, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)) == frozen
    assert apply_escrow_event(frozen, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=100)) == frozen

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0))
    closed = apply_escrow_event(unfrozen, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=400))
    assert closed.state == EscrowState.CLOSED
    assert apply_escrow_event(closed, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=400)) == closed

    with pytest.raises(ValueError):
        apply_escrow_event(closed, EscrowEvent(event_id="e3", action=ActionKind.FREEZE, amount_cents=0))


def test_out_of_bounds_settlement_amounts() -> None:
    ledger = open_escrow(300)
    for amount in (0, 301):
        with pytest.raises(ValueError):
            apply_escrow_event(ledger, EscrowEvent(event_id=f"rel_{amount}", action=ActionKind.RELEASE, amount_cents=amount))
        with pytest.raises(ValueError):
            apply_escrow_event(ledger, EscrowEvent(event_id=f"ref_{amount}", action=ActionKind.REFUND, amount_cents=amount))


def test_replay_escrow_batch_and_error_propagation() -> None:
    events = (
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1000),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1000),
    )
    final_ledger = replay_escrow_batch(1000, events)
    assert final_ledger.held_cents == 0
    assert final_ledger.released_cents == 1000
    assert final_ledger.refunded_cents == 0
    assert final_ledger.state == EscrowState.CLOSED
    assert final_ledger.applied_event_ids == ("e1", "e2", "e3")

    with pytest.raises(ValueError):
        replay_escrow_batch(0, ())

    with pytest.raises(ValueError):
        replay_escrow_batch(
            500,
            (EscrowEvent(event_id="bad", action=ActionKind.RELEASE, amount_cents=501),),
        )
