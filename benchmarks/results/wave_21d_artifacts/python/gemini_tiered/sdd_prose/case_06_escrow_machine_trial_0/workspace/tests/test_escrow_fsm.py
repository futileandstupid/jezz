"""Unit tests for the escrow_fsm package."""

from typing import Any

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


class TestContracts:
    def test_enum_values(self) -> None:
        assert EscrowState.FUNDED.value == "funded"
        assert EscrowState.FROZEN.value == "frozen"
        assert EscrowState.CLOSED.value == "closed"
        assert ActionKind.RELEASE.value == "release"
        assert ActionKind.REFUND.value == "refund"
        assert ActionKind.FREEZE.value == "freeze"
        assert ActionKind.UNFREEZE.value == "unfreeze"

    def test_event_defaults_and_immutability(self) -> None:
        event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
        assert event.amount_cents == 0
        with pytest.raises(ValidationError):
            event.amount_cents = 10  # type: ignore[misc]

    def test_event_rejects_extra_fields_and_negative_amount(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate({"event_id": "e1", "action": "freeze", "extra": 1})
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)

    @pytest.mark.parametrize("bad_amount", [10.0, 10.5, True, False, "100"])
    def test_event_rejects_non_exact_int_amount(self, bad_amount: Any) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=bad_amount)

    def test_ledger_rejects_extra_fields_and_non_positive_principal(self) -> None:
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
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=0,
                held_cents=0,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.CLOSED,
            )

    @pytest.mark.parametrize("bad_cent", [100.0, True, False, "100"])
    def test_ledger_rejects_non_exact_int_fields(self, bad_cent: Any) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=bad_cent,
                held_cents=100,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )

    def test_ledger_enforces_conservation_invariant(self) -> None:
        with pytest.raises(ValidationError, match="Conservation invariant violated"):
            EscrowLedger(
                principal_cents=1000,
                held_cents=500,
                released_cents=400,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )

    def test_ledger_is_frozen(self) -> None:
        ledger = open_escrow(1000)
        with pytest.raises(ValidationError):
            ledger.held_cents = 0  # type: ignore[misc]


class TestOpenEscrow:
    @pytest.mark.parametrize("principal", [1, 10000])
    def test_open_escrow_valid(self, principal: int) -> None:
        ledger = open_escrow(principal)
        assert ledger.principal_cents == principal
        assert ledger.held_cents == principal
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state == EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize("bad_principal", [0, -1, -500, True, False, 100.0, "100"])
    def test_open_escrow_invalid(self, bad_principal: Any) -> None:
        with pytest.raises(ValueError):
            open_escrow(bad_principal)


class TestDisbursements:
    def test_partial_release_and_final_refund_closes_escrow(self) -> None:
        initial = open_escrow(10000)
        after_release = apply_escrow_event(
            initial,
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=4000),
        )
        assert initial.held_cents == 10000
        assert initial.applied_event_ids == ()

        assert after_release.held_cents == 6000
        assert after_release.released_cents == 4000
        assert after_release.refunded_cents == 0
        assert after_release.state == EscrowState.FUNDED
        assert after_release.applied_event_ids == ("e1",)

        after_refund = apply_escrow_event(
            after_release,
            EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=6000),
        )
        assert after_refund.held_cents == 0
        assert after_refund.released_cents == 4000
        assert after_refund.refunded_cents == 6000
        assert after_refund.state == EscrowState.CLOSED
        assert after_refund.applied_event_ids == ("e1", "e2")

    def test_full_release_closes_escrow(self) -> None:
        ledger = open_escrow(5000)
        closed = apply_escrow_event(
            ledger,
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=5000),
        )
        assert closed.held_cents == 0
        assert closed.released_cents == 5000
        assert closed.refunded_cents == 0
        assert closed.state == EscrowState.CLOSED

    @pytest.mark.parametrize("action", [ActionKind.RELEASE, ActionKind.REFUND])
    @pytest.mark.parametrize("amount", [0, 5001])
    def test_disbursement_out_of_range_raises(self, action: ActionKind, amount: int) -> None:
        ledger = open_escrow(5000)
        with pytest.raises(ValueError):
            apply_escrow_event(ledger, EscrowEvent(event_id="bad", action=action, amount_cents=amount))


class TestFreezeUnfreezeAndIdempotency:
    def test_freeze_and_unfreeze_preserve_balances(self) -> None:
        funded = open_escrow(5000)
        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
        )
        assert frozen.state == EscrowState.FROZEN
        assert frozen.held_cents == 5000
        assert frozen.applied_event_ids == ("f1",)

        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
        )
        assert unfrozen.state == EscrowState.FUNDED
        assert unfrozen.held_cents == 5000
        assert unfrozen.applied_event_ids == ("f1", "u1")

    def test_illegal_freeze_unfreeze_transitions(self) -> None:
        funded = open_escrow(5000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="f_bad", action=ActionKind.FREEZE, amount_cents=100),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="u_bad", action=ActionKind.UNFREEZE, amount_cents=0),
            )

        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
        )
        for bad_event in (
            EscrowEvent(event_id="f2", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=100),
            EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=100),
            EscrowEvent(event_id="u_bad2", action=ActionKind.UNFREEZE, amount_cents=100),
        ):
            with pytest.raises(ValueError):
                apply_escrow_event(frozen, bad_event)

    def test_idempotency_across_all_states(self) -> None:
        funded = apply_escrow_event(
            open_escrow(5000),
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=1000),
        )
        assert apply_escrow_event(
            funded,
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=1000),
        ) == funded

        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
        )
        assert apply_escrow_event(
            frozen,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
        ) == frozen

        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
        )
        closed = apply_escrow_event(
            unfrozen,
            EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=4000),
        )
        assert closed.state == EscrowState.CLOSED
        assert apply_escrow_event(
            closed,
            EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=4000),
        ) == closed
        assert apply_escrow_event(
            closed,
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=1000),
        ) == closed

    def test_unseen_event_rejected_in_closed_state(self) -> None:
        closed = apply_escrow_event(
            open_escrow(1000),
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=1000),
        )
        for action in ActionKind:
            amount = 0 if action in (ActionKind.FREEZE, ActionKind.UNFREEZE) else 100
            with pytest.raises(ValueError):
                apply_escrow_event(closed, EscrowEvent(event_id="e_new", action=action, amount_cents=amount))


class TestBatchReconciler:
    def test_empty_batch_returns_funded_ledger(self) -> None:
        ledger = replay_escrow_batch(10000, ())
        assert ledger == open_escrow(10000)

    def test_deterministic_batch_replay_with_duplicates(self) -> None:
        events = (
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=3000),
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=3000),
            EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0),
            EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7000),
            EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7000),
        )
        result = replay_escrow_batch(10000, events)
        assert result.state == EscrowState.CLOSED
        assert result.held_cents == 0
        assert result.released_cents == 3000
        assert result.refunded_cents == 7000
        assert result.applied_event_ids == ("e1", "e2", "e3", "e4")

    def test_invalid_event_mid_batch_propagates_value_error(self) -> None:
        events = (
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=3000),
            EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1000),
        )
        with pytest.raises(ValueError):
            replay_escrow_batch(10000, events)
