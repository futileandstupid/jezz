"""Unit and acceptance tests for the escrow_fsm package."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


class TestContracts:
    def test_enum_values(self) -> None:
        assert EscrowState.FUNDED == "funded"
        assert EscrowState.FROZEN == "frozen"
        assert EscrowState.CLOSED == "closed"
        assert ActionKind.RELEASE == "release"
        assert ActionKind.REFUND == "refund"
        assert ActionKind.FREEZE == "freeze"
        assert ActionKind.UNFREEZE == "unfreeze"

    def test_event_defaults_and_immutability(self) -> None:
        event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
        assert event.amount_cents == 0
        with pytest.raises(ValidationError):
            event.amount_cents = 10  # type: ignore[misc]

    def test_ledger_immutability(self) -> None:
        ledger = open_escrow(1000)
        with pytest.raises(ValidationError):
            ledger.held_cents = 500  # type: ignore[misc]

    def test_reject_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="e1", action=ActionKind.FREEZE, extra_field="x")  # type: ignore[call-arg]
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=100,
                held_cents=100,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.FUNDED,
                extra_field="x",  # type: ignore[call-arg]
            )

    def test_reject_empty_event_id_and_negative_amount(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="", action=ActionKind.FREEZE)
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)

    @pytest.mark.parametrize("bad_value", [True, False, 100.0, "100"])
    def test_reject_non_exact_int_on_event_and_ledger(self, bad_value: object) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(
                event_id="e1",
                action=ActionKind.RELEASE,
                amount_cents=bad_value,  # type: ignore[arg-type]
            )
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=bad_value,  # type: ignore[arg-type]
                held_cents=100,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )

    def test_reject_cent_conservation_violation(self) -> None:
        with pytest.raises(ValidationError, match="Cent conservation violated"):
            EscrowLedger(
                principal_cents=1000,
                held_cents=500,
                released_cents=300,
                refunded_cents=100,
                state=EscrowState.FUNDED,
            )


class TestOpenEscrow:
    def test_open_valid_escrow(self) -> None:
        ledger = open_escrow(10000)
        assert ledger.principal_cents == 10000
        assert ledger.held_cents == 10000
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state == EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize("bad_principal", [0, -500, True, False, 100.0, "100"])
    def test_open_invalid_principal(self, bad_principal: object) -> None:
        with pytest.raises(ValueError):
            open_escrow(bad_principal)  # type: ignore[arg-type]


class TestTransitions:
    def test_partial_release_and_refund_closes_at_zero(self) -> None:
        initial = open_escrow(1000)
        after_release = apply_escrow_event(
            initial,
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=600),
        )
        assert after_release.held_cents == 400
        assert after_release.released_cents == 600
        assert after_release.refunded_cents == 0
        assert after_release.state == EscrowState.FUNDED
        assert after_release.applied_event_ids == ("e1",)
        assert initial.held_cents == 1000
        assert initial.applied_event_ids == ()

        after_refund = apply_escrow_event(
            after_release,
            EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=400),
        )
        assert after_refund.held_cents == 0
        assert after_refund.released_cents == 600
        assert after_refund.refunded_cents == 400
        assert after_refund.state == EscrowState.CLOSED
        assert after_refund.applied_event_ids == ("e1", "e2")

    def test_freeze_and_unfreeze_round_trip(self) -> None:
        ledger = open_escrow(500)
        frozen = apply_escrow_event(
            ledger,
            EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
        )
        assert frozen.state == EscrowState.FROZEN
        assert frozen.held_cents == 500
        assert frozen.applied_event_ids == ("e1",)

        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0),
        )
        assert unfrozen.state == EscrowState.FUNDED
        assert unfrozen.held_cents == 500
        assert unfrozen.applied_event_ids == ("e1", "e2")

    def test_reject_invalid_actions_while_frozen(self) -> None:
        frozen = apply_escrow_event(
            open_escrow(500),
            EscrowEvent(event_id="e1", action=ActionKind.FREEZE),
        )
        for event in (
            EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=100),
            EscrowEvent(event_id="e3", action=ActionKind.REFUND, amount_cents=100),
            EscrowEvent(event_id="e4", action=ActionKind.FREEZE, amount_cents=0),
        ):
            with pytest.raises(ValueError):
                apply_escrow_event(frozen, event)

    def test_reject_unfreeze_while_funded(self) -> None:
        funded = open_escrow(500)
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="e1", action=ActionKind.UNFREEZE, amount_cents=0),
            )

    def test_reject_nonzero_amount_on_freeze_or_unfreeze(self) -> None:
        funded = open_escrow(500)
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=1),
            )
        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0),
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=1),
            )

    @pytest.mark.parametrize("action", [ActionKind.RELEASE, ActionKind.REFUND])
    @pytest.mark.parametrize("bad_amount", [0, 501])
    def test_reject_out_of_bounds_monetary_amounts(
        self,
        action: ActionKind,
        bad_amount: int,
    ) -> None:
        funded = open_escrow(500)
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="e1", action=action, amount_cents=bad_amount),
            )


class TestIdempotencyAndClosedState:
    def test_duplicate_event_id_is_noop_in_funded_frozen_and_closed(self) -> None:
        e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=200)
        funded = apply_escrow_event(open_escrow(500), e1)
        assert apply_escrow_event(funded, e1) == funded

        e2 = EscrowEvent(event_id="e2", action=ActionKind.FREEZE)
        frozen = apply_escrow_event(funded, e2)
        assert apply_escrow_event(frozen, e2) == frozen
        assert apply_escrow_event(frozen, e1) == frozen

        e3 = EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE)
        unfrozen = apply_escrow_event(frozen, e3)
        e4 = EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=300)
        closed = apply_escrow_event(unfrozen, e4)
        assert closed.state == EscrowState.CLOSED
        assert apply_escrow_event(closed, e4) == closed
        assert apply_escrow_event(closed, e1) == closed

    def test_reject_unseen_event_in_closed_state(self) -> None:
        e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=500)
        closed = apply_escrow_event(open_escrow(500), e1)
        assert closed.state == EscrowState.CLOSED
        for action, amount in [
            (ActionKind.RELEASE, 1),
            (ActionKind.REFUND, 1),
            (ActionKind.FREEZE, 0),
            (ActionKind.UNFREEZE, 0),
        ]:
            with pytest.raises(ValueError):
                apply_escrow_event(
                    closed,
                    EscrowEvent(event_id="e2", action=action, amount_cents=amount),
                )


class TestReconciler:
    def test_empty_batch(self) -> None:
        ledger = replay_escrow_batch(1000, ())
        assert ledger.principal_cents == 1000
        assert ledger.held_cents == 1000
        assert ledger.state == EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    def test_batch_reconciliation_with_duplicates(self) -> None:
        e1 = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
        e2 = EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE)
        e3 = EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=400)
        e4 = EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=600)
        ledger = replay_escrow_batch(1000, (e1, e1, e2, e3, e3, e4, e4))
        assert ledger.state == EscrowState.CLOSED
        assert ledger.held_cents == 0
        assert ledger.released_cents == 400
        assert ledger.refunded_cents == 600
        assert ledger.applied_event_ids == ("e1", "e2", "e3", "e4")

    def test_batch_error_propagation(self) -> None:
        with pytest.raises(ValueError):
            replay_escrow_batch(0, ())
        events = (
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=100),
            EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=500),
        )
        with pytest.raises(ValueError):
            replay_escrow_batch(400, events)
