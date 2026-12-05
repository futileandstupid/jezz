import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def test_open_escrow_valid() -> None:
    ledger = open_escrow(10000)
    assert ledger.principal_cents == 10000
    assert ledger.held_cents == 10000
    assert ledger.released_cents == 0
    assert ledger.refunded_cents == 0
    assert ledger.state == EscrowState.FUNDED
    assert ledger.applied_event_ids == ()

    minimal = open_escrow(1)
    assert minimal.principal_cents == 1
    assert minimal.held_cents == 1


@pytest.mark.parametrize("bad_principal", [0, -1, -500, True, False])
def test_open_escrow_rejects_invalid_principal(bad_principal: object) -> None:
    with pytest.raises(ValueError):
        open_escrow(bad_principal)  # type: ignore[arg-type]


def test_model_strictness_and_cent_conservation() -> None:
    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=10, extra_field=1)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-5)

    with pytest.raises(ValidationError):
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=True)

    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=100,
            held_cents=50,
            released_cents=25,
            refunded_cents=10,
            state=EscrowState.FUNDED,
        )

    with pytest.raises(ValidationError):
        EscrowLedger(
            principal_cents=100,
            held_cents=100,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.FUNDED,
            unknown="x",  # type: ignore[call-arg]
        )

    event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
    with pytest.raises(ValidationError):
        event.amount_cents = 10  # type: ignore[misc]


def test_partial_release_and_full_refund_closes_escrow() -> None:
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
        EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=500),
    )
    assert closed.held_cents == 0
    assert closed.released_cents == 500
    assert closed.refunded_cents == 0
    assert closed.state == EscrowState.CLOSED


def test_disbursement_validation_errors() -> None:
    ledger = open_escrow(500)
    for action in (ActionKind.RELEASE, ActionKind.REFUND):
        with pytest.raises(ValueError):
            apply_escrow_event(ledger, EscrowEvent(event_id="zero", action=action, amount_cents=0))
        with pytest.raises(ValueError):
            apply_escrow_event(ledger, EscrowEvent(event_id="over", action=action, amount_cents=501))

    frozen = apply_escrow_event(ledger, EscrowEvent(event_id="f1", action=ActionKind.FREEZE))
    for action in (ActionKind.RELEASE, ActionKind.REFUND):
        with pytest.raises(ValueError):
            apply_escrow_event(frozen, EscrowEvent(event_id="disb", action=action, amount_cents=100))


def test_freeze_unfreeze_lifecycle_and_errors() -> None:
    ledger = open_escrow(500)
    with pytest.raises(ValueError):
        apply_escrow_event(ledger, EscrowEvent(event_id="bad-unfreeze", action=ActionKind.UNFREEZE))
    with pytest.raises(ValueError):
        apply_escrow_event(ledger, EscrowEvent(event_id="bad-freeze", action=ActionKind.FREEZE, amount_cents=10))

    frozen = apply_escrow_event(ledger, EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0))
    assert frozen.state == EscrowState.FROZEN
    assert frozen.held_cents == 500
    assert frozen.applied_event_ids == ("f1",)

    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="double-freeze", action=ActionKind.FREEZE))
    with pytest.raises(ValueError):
        apply_escrow_event(frozen, EscrowEvent(event_id="bad-unfreeze-amt", action=ActionKind.UNFREEZE, amount_cents=5))

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0))
    assert unfrozen.state == EscrowState.FUNDED
    assert unfrozen.held_cents == 500
    assert unfrozen.applied_event_ids == ("f1", "u1")


def test_idempotency_across_all_states_and_closed_guard() -> None:
    funded = open_escrow(1000)
    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)
    funded_after_e1 = apply_escrow_event(funded, e1)
    assert apply_escrow_event(funded_after_e1, e1) is funded_after_e1

    e2 = EscrowEvent(event_id="e2", action=ActionKind.FREEZE)
    frozen = apply_escrow_event(funded_after_e1, e2)
    assert apply_escrow_event(frozen, e2) is frozen
    assert apply_escrow_event(frozen, e1) is frozen

    unfrozen = apply_escrow_event(frozen, EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE))
    closed = apply_escrow_event(
        unfrozen,
        EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=600),
    )
    assert closed.state == EscrowState.CLOSED
    assert apply_escrow_event(closed, e1) is closed
    assert apply_escrow_event(closed, e2) is closed

    for action in ActionKind:
        with pytest.raises(ValueError):
            apply_escrow_event(closed, EscrowEvent(event_id="unseen", action=action, amount_cents=0))


def test_replay_escrow_batch() -> None:
    empty = replay_escrow_batch(250, ())
    assert empty.principal_cents == 250
    assert empty.held_cents == 250
    assert empty.state == EscrowState.FUNDED

    e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=300)
    e2 = EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0)
    e3 = EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0)
    e4 = EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=700)

    final = replay_escrow_batch(1000, (e1, e1, e2, e3, e4))
    assert final.held_cents == 0
    assert final.released_cents == 300
    assert final.refunded_cents == 700
    assert final.state == EscrowState.CLOSED
    assert final.applied_event_ids == ("e1", "e2", "e3", "e4")

    with pytest.raises(ValueError):
        replay_escrow_batch(0, ())

    with pytest.raises(ValueError):
        replay_escrow_batch(100, (EscrowEvent(event_id="bad", action=ActionKind.RELEASE, amount_cents=101),))
