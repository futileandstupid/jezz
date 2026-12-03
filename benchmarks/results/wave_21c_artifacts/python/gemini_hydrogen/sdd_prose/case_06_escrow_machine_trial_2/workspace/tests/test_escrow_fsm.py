"""Unit tests for the escrow finite-state machine (escrow_fsm)."""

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


def test_contracts_validation_and_immutability() -> None:
    with pytest.raises(ValidationError):
        EscrowEvent.model_validate({"event_id": "e1", "action": "release", "extra": 1})

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)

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
                "unexpected": True,
            }
        )

    event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
    ledger = open_escrow(100)
    with pytest.raises(ValidationError):
        setattr(event, "amount_cents", 10)
    with pytest.raises(ValidationError):
        setattr(ledger, "held_cents", 0)


def test_open_escrow_valid() -> None:
    ledger = open_escrow(10_000)
    assert ledger.principal_cents == 10_000
    assert ledger.held_cents == 10_000
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()
    _assert_conserved(ledger)


@pytest.mark.parametrize("bad_principal", [0, -500, True, False, 10.5, "100", None])
def test_open_escrow_invalid_principal(bad_principal: Any) -> None:
    with pytest.raises(ValueError):
        open_escrow(bad_principal)


def test_partial_release_refund_and_full_closure() -> None:
    ledger = open_escrow(1_000)
    _assert_conserved(ledger)

    ledger = apply_escrow_event(
        ledger, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)
    )
    assert ledger.held_cents == 600
    assert ledger.released_cents == 400
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    _assert_conserved(ledger)

    ledger = apply_escrow_event(
        ledger, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=350)
    )
    assert ledger.held_cents == 250
    assert ledger.released_cents == 400
    assert ledger.refunded_cents == 350
    assert ledger.state == EscrowState.FUNDED
    _assert_conserved(ledger)

    ledger = apply_escrow_event(
        ledger, EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=250)
    )
    assert ledger.held_cents == 0
    assert ledger.released_cents == 650
    assert ledger.refunded_cents == 350
    assert ledger.state == EscrowState.CLOSED
    assert ledger.applied_event_ids == ("e1", "e2", "e3")
    _assert_conserved(ledger)


@pytest.mark.parametrize("action", [ActionKind.RELEASE, ActionKind.REFUND])
@pytest.mark.parametrize("bad_amount", [0, 501])
def test_settlement_boundary_amounts_rejected(action: ActionKind, bad_amount: int) -> None:
    ledger = open_escrow(500)
    with pytest.raises(ValueError):
        apply_escrow_event(ledger, EscrowEvent(event_id="e1", action=action, amount_cents=bad_amount))


def test_freeze_and_unfreeze_lifecycle_and_guards() -> None:
    ledger = open_escrow(500)

    with pytest.raises(ValueError):
        apply_escrow_event(ledger, EscrowEvent(event_id="e_bad", action=ActionKind.UNFREEZE))

    with pytest.raises(ValueError):
        apply_escrow_event(
            ledger, EscrowEvent(event_id="e_bad2", action=ActionKind.FREEZE, amount_cents=10)
        )

    frozen = apply_escrow_event(ledger, EscrowEvent(event_id="e1", action=ActionKind.FREEZE))
    assert frozen.state == EscrowState.FROZEN
    assert frozen.held_cents == 500
    _assert_conserved(frozen)

    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="e_rel", action=ActionKind.RELEASE, amount_cents=100)
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="e_ref", action=ActionKind.REFUND, amount_cents=100)
        )
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="e_frz", action=ActionKind.FREEZE))
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="e_unfrz_bad", action=ActionKind.UNFREEZE, amount_cents=1)
        )

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE))
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.applied_event_ids == ("e1", "e2")
    _assert_conserved(unfrozen)


def test_idempotency_in_all_states_and_closed_rejection() -> None:
    funded = apply_escrow_event(
        open_escrow(500),
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    dup_funded = apply_escrow_event(
        funded, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200)
    )
    assert dup_funded is funded

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="e2", action=ActionKind.FREEZE))
    dup_frozen = apply_escrow_event(
        frozen, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200)
    )
    assert dup_frozen is frozen

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE))
    closed = apply_escrow_event(
        unfrozen, EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=300)
    )
    assert closed.state == EscrowState.CLOSED
    dup_closed = apply_escrow_event(
        closed, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200)
    )
    assert dup_closed is closed

    with pytest.raises(ValueError):
        apply_escrow_event(
            closed, EscrowEvent(event_id="e_new", action=ActionKind.FREEZE)
        )


def test_replay_escrow_batch_success_and_failure() -> None:
    events = (
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE),
        EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE),
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE),
        EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1_000),
    )
    final_ledger = replay_escrow_batch(1_000, events)
    assert final_ledger.state == EscrowState.CLOSED
    assert final_ledger.held_cents == 0
    assert final_ledger.released_cents == 1_000
    assert final_ledger.refunded_cents == 0
    assert final_ledger.applied_event_ids == ("e1", "e2", "e3")
    _assert_conserved(final_ledger)

    with pytest.raises(ValueError):
        replay_escrow_batch(0, ())

    bad_events = (
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE),
        EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=100),
    )
    with pytest.raises(ValueError):
        replay_escrow_batch(1_000, bad_events)
