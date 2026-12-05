"""Unit tests for the Escrow Finite State Machine."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


class TestContracts:
    def test_enum_values(self) -> None:
        assert EscrowState.FUNDED.value == "funded"
        assert EscrowState.FROZEN.value == "frozen"
        assert EscrowState.CLOSED.value == "closed"
        assert ActionKind.RELEASE.value == "release"
        assert ActionKind.REFUND.value == "refund"
        assert ActionKind.FREEZE.value == "freeze"
        assert ActionKind.UNFREEZE.value == "unfreeze"

    def test_escrow_event_defaults_and_immutability(self) -> None:
        event = EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE)
        assert event.amount_cents == 0
        with pytest.raises(ValidationError):
            event.amount_cents = 10  # type: ignore[misc]

    def test_escrow_event_rejects_invalid_and_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="", action=ActionKind.FREEZE)
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=-1)
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, unexpected="nope")  # type: ignore[call-arg]

    def test_escrow_ledger_validation(self) -> None:
        ledger = EscrowLedger(
            principal_cents=1000,
            held_cents=1000,
            released_cents=0,
            refunded_cents=0,
            state=EscrowState.FUNDED,
        )
        assert ledger.applied_event_ids == ()
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=0,
                held_cents=0,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=100,
                held_cents=100,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.FUNDED,
                extra_field=1,  # type: ignore[call-arg]
            )


class TestOpenEscrow:
    def test_open_escrow_valid(self) -> None:
        ledger = open_escrow(10000)
        assert ledger.principal_cents == 10000
        assert ledger.held_cents == 10000
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state == EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize("invalid_principal", [0, -1, -500, True, False])
    def test_open_escrow_rejects_invalid_principal(self, invalid_principal: int) -> None:
        with pytest.raises(ValueError):
            open_escrow(invalid_principal)


class TestIdempotencyAndClosedState:
    def test_duplicate_event_is_idempotent_in_all_states(self) -> None:
        funded = open_escrow(5000)
        ev1 = EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=1000)
        funded_after = apply_escrow_event(funded, ev1)
        assert apply_escrow_event(funded_after, ev1) is funded_after

        ev_freeze = EscrowEvent(event_id="ev-freeze", action=ActionKind.FREEZE)
        frozen = apply_escrow_event(funded_after, ev_freeze)
        assert apply_escrow_event(frozen, ev1) is frozen
        assert apply_escrow_event(frozen, ev_freeze) is frozen

        ev_unfreeze = EscrowEvent(event_id="ev-unfreeze", action=ActionKind.UNFREEZE)
        unfrozen = apply_escrow_event(frozen, ev_unfreeze)
        ev_close = EscrowEvent(event_id="ev-close", action=ActionKind.REFUND, amount_cents=4000)
        closed = apply_escrow_event(unfrozen, ev_close)
        assert closed.state == EscrowState.CLOSED
        assert apply_escrow_event(closed, ev1) is closed
        assert apply_escrow_event(closed, ev_close) is closed

    def test_unseen_event_rejected_when_closed(self) -> None:
        ledger = open_escrow(1000)
        closed = apply_escrow_event(
            ledger, EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=1000)
        )
        assert closed.state == EscrowState.CLOSED
        with pytest.raises(ValueError, match="closed"):
            apply_escrow_event(
                closed, EscrowEvent(event_id="ev-2", action=ActionKind.FREEZE)
            )


class TestFreezeAndUnfreeze:
    def test_freeze_and_unfreeze_cycle(self) -> None:
        ledger = open_escrow(5000)
        frozen = apply_escrow_event(
            ledger, EscrowEvent(event_id="f-1", action=ActionKind.FREEZE, amount_cents=0)
        )
        assert frozen.state == EscrowState.FROZEN
        assert frozen.held_cents == 5000
        assert frozen.applied_event_ids == ("f-1",)

        unfrozen = apply_escrow_event(
            frozen, EscrowEvent(event_id="u-1", action=ActionKind.UNFREEZE, amount_cents=0)
        )
        assert unfrozen.state == EscrowState.FUNDED
        assert unfrozen.held_cents == 5000
        assert unfrozen.applied_event_ids == ("f-1", "u-1")

    def test_freeze_and_unfreeze_validation_errors(self) -> None:
        funded = open_escrow(5000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded, EscrowEvent(event_id="f-bad-amt", action=ActionKind.FREEZE, amount_cents=100)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded, EscrowEvent(event_id="u-bad-state", action=ActionKind.UNFREEZE)
            )

        frozen = apply_escrow_event(
            funded, EscrowEvent(event_id="f-ok", action=ActionKind.FREEZE)
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen, EscrowEvent(event_id="f-twice", action=ActionKind.FREEZE)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen, EscrowEvent(event_id="u-bad-amt", action=ActionKind.UNFREEZE, amount_cents=1)
            )


class TestReleaseAndRefund:
    def test_partial_release_and_full_refund_closes_escrow(self) -> None:
        ledger = open_escrow(10000)
        after_release = apply_escrow_event(
            ledger, EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=4000)
        )
        assert after_release.held_cents == 6000
        assert after_release.released_cents == 4000
        assert after_release.refunded_cents == 0
        assert after_release.state == EscrowState.FUNDED
        assert after_release.applied_event_ids == ("ev-1",)

        after_refund = apply_escrow_event(
            after_release,
            EscrowEvent(event_id="ev-2", action=ActionKind.REFUND, amount_cents=6000),
        )
        assert after_refund.held_cents == 0
        assert after_refund.released_cents == 4000
        assert after_refund.refunded_cents == 6000
        assert after_refund.state == EscrowState.CLOSED
        assert after_refund.applied_event_ids == ("ev-1", "ev-2")

    def test_full_release_closes_escrow(self) -> None:
        ledger = open_escrow(2500)
        closed = apply_escrow_event(
            ledger, EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=2500)
        )
        assert closed.held_cents == 0
        assert closed.released_cents == 2500
        assert closed.state == EscrowState.CLOSED

    def test_release_and_refund_errors(self) -> None:
        funded = open_escrow(5000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded, EscrowEvent(event_id="r-zero", action=ActionKind.RELEASE, amount_cents=0)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded, EscrowEvent(event_id="rf-zero", action=ActionKind.REFUND, amount_cents=0)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded, EscrowEvent(event_id="r-over", action=ActionKind.RELEASE, amount_cents=5001)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded, EscrowEvent(event_id="rf-over", action=ActionKind.REFUND, amount_cents=5001)
            )

        frozen = apply_escrow_event(
            funded, EscrowEvent(event_id="f-1", action=ActionKind.FREEZE)
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen, EscrowEvent(event_id="r-frozen", action=ActionKind.RELEASE, amount_cents=100)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen, EscrowEvent(event_id="rf-frozen", action=ActionKind.REFUND, amount_cents=100)
            )


class TestReconciler:
    def test_replay_escrow_batch_full_scenario(self) -> None:
        events = (
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE),
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE),
            EscrowEvent(event_id="ev-2", action=ActionKind.UNFREEZE),
            EscrowEvent(event_id="ev-3", action=ActionKind.RELEASE, amount_cents=3500),
            EscrowEvent(event_id="ev-3", action=ActionKind.RELEASE, amount_cents=3500),
            EscrowEvent(event_id="ev-4", action=ActionKind.REFUND, amount_cents=6500),
            EscrowEvent(event_id="ev-4", action=ActionKind.REFUND, amount_cents=6500),
        )
        final_ledger = replay_escrow_batch(10000, events)
        assert final_ledger.principal_cents == 10000
        assert final_ledger.held_cents == 0
        assert final_ledger.released_cents == 3500
        assert final_ledger.refunded_cents == 6500
        assert (
            final_ledger.held_cents + final_ledger.released_cents + final_ledger.refunded_cents
            == final_ledger.principal_cents
        )
        assert final_ledger.state == EscrowState.CLOSED
        assert final_ledger.applied_event_ids == ("ev-1", "ev-2", "ev-3", "ev-4")

    def test_replay_escrow_batch_propagates_errors(self) -> None:
        with pytest.raises(ValueError):
            replay_escrow_batch(0, ())
        with pytest.raises(ValueError):
            replay_escrow_batch(
                1000,
                (
                    EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=1000),
                    EscrowEvent(event_id="ev-2", action=ActionKind.REFUND, amount_cents=1),
                ),
            )
