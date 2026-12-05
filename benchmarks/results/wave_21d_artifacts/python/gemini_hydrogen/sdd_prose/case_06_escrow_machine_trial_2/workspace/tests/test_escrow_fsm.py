"""Unit tests for the Escrow FSM and batch reconciler."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def test_contracts_validation_rejects_invalid_fields() -> None:
    """REQ-1: Reject negative amounts, invalid actions, non-positive principals, and extra fields."""
    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)

    with pytest.raises(ValidationError):
        EscrowEvent.model_validate({"event_id": "e1", "action": "invalid", "amount_cents": 10})

    with pytest.raises(ValidationError):
        EscrowEvent.model_validate(
            {"event_id": "e1", "action": "release", "amount_cents": 10, "unexpected": 1}
        )

    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=0,
            held_cents=0,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.FUNDED,
        )

    for field in ("held_cents", "released_cents", "refunded_cents"):
        kwargs: dict[str, object] = {
            "principal_cents": 100,
            "held_cents": 100,
            "released_cents": 0,
            "refunded_cents": 0,
            "state": EscrowState.FUNDED,
            field: -1,
        }
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(kwargs)

    with pytest.raises(ValidationError):
        EscrowLedger.model_validate(
            {
                "principal_cents": 100,
                "held_cents": 100,
                "released_cents": 0,
                "refunded_cents": 0,
                "state": EscrowState.FUNDED,
                "extra_field": "bad",
            }
        )


def test_open_escrow_valid_and_invalid() -> None:
    """REQ-2: open_escrow initializes FUNDED ledger for >= 1 and rejects < 1, bool, or non-int."""
    ledger = open_escrow(10000)
    assert ledger == EscrowLedger(
        principal_cents=10000,
        held_cents=10000,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )

    for bad_principal in (0, -500, True, False):
        with pytest.raises(ValueError):
            open_escrow(bad_principal)

    with pytest.raises(ValueError):
        open_escrow(100.5)  # type: ignore[arg-type]


def test_partial_release_and_full_refund_closes_ledger() -> None:
    """REQ-7: Partial disbursement keeps FUNDED; full disbursement closes ledger and conserves principal."""
    ledger = open_escrow(1000)
    after_release = apply_escrow_event(
        ledger,
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400),
    )
    assert after_release.held_cents == 600
    assert after_release.released_cents == 400
    assert after_release.refunded_cents == 0
    assert after_release.state == EscrowState.FUNDED
    assert after_release.applied_event_ids == ("e1",)
    assert after_release.held_cents + after_release.released_cents + after_release.refunded_cents == 1000

    after_refund = apply_escrow_event(
        after_release,
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600),
    )
    assert after_refund.held_cents == 0
    assert after_refund.released_cents == 400
    assert after_refund.refunded_cents == 600
    assert after_refund.state == EscrowState.CLOSED
    assert after_refund.applied_event_ids == ("e1", "e2")


def test_idempotency_across_all_states_and_closed_rejection() -> None:
    """REQ-3 & REQ-4: Duplicate event_id is a no-op in any state; unseen event on CLOSED raises ValueError."""
    funded = apply_escrow_event(
        open_escrow(500),
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200),
    )
    assert apply_escrow_event(funded, EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200)) is funded

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0))
    assert apply_escrow_event(frozen, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)) is frozen

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0))
    closed = apply_escrow_event(unfrozen, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=300))
    assert closed.state == EscrowState.CLOSED

    assert apply_escrow_event(closed, EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=300)) is closed

    for action in ActionKind:
        amount = 0 if action in (ActionKind.FREEZE, ActionKind.UNFREEZE) else 1
        with pytest.raises(ValueError):
            apply_escrow_event(closed, EscrowEvent(event_id="unseen", action=action, amount_cents=amount))


def test_freeze_and_unfreeze_transitions_and_errors() -> None:
    """REQ-5 & REQ-6: Valid FREEZE/UNFREEZE transitions and ValueError on wrong state or non-zero amount."""
    funded = open_escrow(500)

    with pytest.raises(ValueError):
        apply_escrow_event(funded, EscrowEvent(event_id="bad_f", action=ActionKind.FREEZE, amount_cents=10))

    with pytest.raises(ValueError):
        apply_escrow_event(funded, EscrowEvent(event_id="bad_u", action=ActionKind.UNFREEZE, amount_cents=0))

    frozen = apply_escrow_event(funded, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0))
    assert frozen.state == EscrowState.FROZEN
    assert frozen.held_cents == 500

    for bad_event in (
        EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=100),
        EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=100),
        EscrowEvent(event_id="f2", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="u_amt", action=ActionKind.UNFREEZE, amount_cents=1),
    ):
        with pytest.raises(ValueError):
            apply_escrow_event(frozen, bad_event)

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0))
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.applied_event_ids == ("f1", "u1")


def test_disbursement_bounds_raise_value_error() -> None:
    """REQ-7: Zero or over-held disbursements raise ValueError."""
    funded = open_escrow(500)
    for action in (ActionKind.RELEASE, ActionKind.REFUND):
        with pytest.raises(ValueError):
            apply_escrow_event(funded, EscrowEvent(event_id=f"{action.value}_0", action=action, amount_cents=0))
        with pytest.raises(ValueError):
            apply_escrow_event(funded, EscrowEvent(event_id=f"{action.value}_over", action=action, amount_cents=501))


def test_replay_escrow_batch_and_error_propagation() -> None:
    """REQ-8: Batch replay reconciles deterministically with idempotent duplicate and propagates ValueError."""
    events = (
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=300),
        EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0),
        EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0),
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=300),
        EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=700),
    )
    final_ledger = replay_escrow_batch(1000, events)
    assert final_ledger.state == EscrowState.CLOSED
    assert final_ledger.held_cents == 0
    assert final_ledger.released_cents == 300
    assert final_ledger.refunded_cents == 700
    assert final_ledger.applied_event_ids == ("e1", "e2", "e3", "e4")

    bad_events = (
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=600),
        EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=500),
    )
    with pytest.raises(ValueError):
        replay_escrow_batch(1000, bad_events)
