"""Unit and acceptance tests for the Escrow Finite State Machine."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def test_open_escrow_valid_principal() -> None:
    ledger = open_escrow(10_000)
    assert ledger.principal_cents == 10_000
    assert ledger.held_cents == 10_000
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()


@pytest.mark.parametrize("invalid_principal", [0, -500, True, False])
def test_open_escrow_rejects_invalid_principal(invalid_principal: int) -> None:
    with pytest.raises(ValueError):
        open_escrow(invalid_principal)


def test_partial_release_and_full_refund_closes_escrow() -> None:
    ledger = open_escrow(1_000)
    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)
    e2 = EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)

    after_e1 = apply_escrow_event(ledger, e1)
    assert after_e1.held_cents == 600
    assert after_e1.released_cents == 400
    assert after_e1.refunded_cents == 0
    assert after_e1.state == EscrowState.FUNDED
    assert after_e1.applied_event_ids == ("e1",)
    assert after_e1.held_cents + after_e1.released_cents + after_e1.refunded_cents == 1_000

    after_e2 = apply_escrow_event(after_e1, e2)
    assert after_e2.held_cents == 0
    assert after_e2.released_cents == 400
    assert after_e2.refunded_cents == 600
    assert after_e2.state == EscrowState.CLOSED
    assert after_e2.applied_event_ids == ("e1", "e2")
    assert after_e2.held_cents + after_e2.released_cents + after_e2.refunded_cents == 1_000


def test_freeze_and_unfreeze_cycle() -> None:
    ledger = open_escrow(500)
    f1 = EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)
    u1 = EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)

    frozen = apply_escrow_event(ledger, f1)
    assert frozen.state == EscrowState.FROZEN
    assert frozen.held_cents == 500
    assert frozen.applied_event_ids == ("f1",)

    unfrozen = apply_escrow_event(frozen, u1)
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.held_cents == 500
    assert unfrozen.applied_event_ids == ("f1", "u1")


def test_freeze_and_unfreeze_reject_invalid_amounts_and_states() -> None:
    funded = open_escrow(500)
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="f_bad_amt", action=ActionKind.FREEZE, amount_cents=10),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="u_bad_state", action=ActionKind.UNFREEZE, amount_cents=0),
        )

    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
    )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="f_again", action=ActionKind.FREEZE, amount_cents=0),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="u_bad_amt", action=ActionKind.UNFREEZE, amount_cents=1),
        )


def test_disbursement_rejects_frozen_zero_and_overdraft() -> None:
    funded = open_escrow(500)
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="r_zero", action=ActionKind.RELEASE, amount_cents=0),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="r_over", action=ActionKind.RELEASE, amount_cents=501),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            funded,
            EscrowEvent(event_id="ref_over", action=ActionKind.REFUND, amount_cents=501),
        )

    frozen = apply_escrow_event(
        funded,
        EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
    )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="r_frozen", action=ActionKind.RELEASE, amount_cents=100),
        )
    with pytest.raises(ValueError):
        apply_escrow_event(
            frozen,
            EscrowEvent(event_id="ref_frozen", action=ActionKind.REFUND, amount_cents=100),
        )


def test_idempotent_duplicate_event_across_all_states_and_closed_rejection() -> None:
    funded = open_escrow(500)
    f1 = EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)
    frozen = apply_escrow_event(funded, f1)
    assert apply_escrow_event(frozen, f1) == frozen

    u1 = EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)
    re_funded = apply_escrow_event(frozen, u1)
    assert apply_escrow_event(re_funded, u1) == re_funded

    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=500)
    closed = apply_escrow_event(re_funded, e1)
    assert closed.state == EscrowState.CLOSED
    assert apply_escrow_event(closed, e1) == closed
    assert apply_escrow_event(closed, f1) == closed

    with pytest.raises(ValueError):
        apply_escrow_event(
            closed,
            EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=1),
        )


def test_replay_escrow_batch_with_duplicates() -> None:
    e1_freeze = EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0)
    e2_unfreeze = EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0)
    e3_release = EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1_000)

    result = replay_escrow_batch(
        1_000,
        (e1_freeze, e1_freeze, e2_unfreeze, e3_release),
    )
    assert result.state == EscrowState.CLOSED
    assert result.held_cents == 0
    assert result.released_cents == 1_000
    assert result.refunded_cents == 0
    assert result.applied_event_ids == ("e1", "e2", "e3")


def test_model_containment_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.FREEZE, unexpected=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=100,
            held_cents=100,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.FUNDED,
            unexpected=1,  # type: ignore[call-arg]
        )
