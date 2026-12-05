"""Unit tests for the deterministic escrow FSM and batch reconciler."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


class TestContractsAndValidation:
    def test_enum_values(self) -> None:
        assert EscrowState.FUNDED.value == "funded"
        assert EscrowState.FROZEN.value == "frozen"
        assert EscrowState.CLOSED.value == "closed"
        assert ActionKind.RELEASE.value == "release"
        assert ActionKind.REFUND.value == "refund"
        assert ActionKind.FREEZE.value == "freeze"
        assert ActionKind.UNFREEZE.value == "unfreeze"

    def test_models_are_immutable(self) -> None:
        event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
        ledger = open_escrow(1_000)
        with pytest.raises(ValidationError):
            event.amount_cents = 10  # type: ignore[misc]
        with pytest.raises(ValidationError):
            ledger.held_cents = 500  # type: ignore[misc]

    def test_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {"event_id": "e1", "action": "freeze", "extra_field": 123}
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

    def test_empty_event_id_and_negative_amount_rejected(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="", action=ActionKind.FREEZE)
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)

    @pytest.mark.parametrize("bad_value", [True, False, 100.0, 100.5, "100"])
    def test_strict_int_rejects_bool_float_and_str(self, bad_value: object) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {"event_id": "e1", "action": "release", "amount_cents": bad_value}
            )
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    "principal_cents": bad_value,
                    "held_cents": 100,
                    "released_cents": 0,
                    "refunded_cents": 0,
                    "state": "funded",
                }
            )

    def test_ledger_conservation_and_state_invariants(self) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=1_000,
                held_cents=500,
                released_cents=400,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=1_000,
                held_cents=1_000,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.CLOSED,
            )
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=1_000,
                held_cents=0,
                released_cents=1_000,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )


class TestOpenAndFreezeTransitions:
    def test_open_escrow_valid(self) -> None:
        ledger = open_escrow(10_000)
        assert ledger.principal_cents == 10_000
        assert ledger.held_cents == 10_000
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state is EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize("bad_principal", [0, -500, True, False, 100.0, "100"])
    def test_open_escrow_rejects_invalid_principal(self, bad_principal: object) -> None:
        with pytest.raises(ValueError):
            open_escrow(bad_principal)  # type: ignore[arg-type]

    def test_freeze_and_unfreeze_roundtrip(self) -> None:
        funded = open_escrow(5_000)
        frozen = apply_escrow_event(
            funded, EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0)
        )
        assert frozen.state is EscrowState.FROZEN
        assert frozen.held_cents == 5_000
        assert frozen.applied_event_ids == ("e1",)
        assert funded.state is EscrowState.FUNDED

        unfrozen = apply_escrow_event(
            frozen, EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0)
        )
        assert unfrozen.state is EscrowState.FUNDED
        assert unfrozen.held_cents == 5_000
        assert unfrozen.applied_event_ids == ("e1", "e2")

    def test_freeze_unfreeze_rejects_nonzero_amount_or_wrong_state(self) -> None:
        funded = open_escrow(5_000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=100),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0),
            )
        frozen = apply_escrow_event(
            funded, EscrowEvent(event_id="e3", action=ActionKind.FREEZE)
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen, EscrowEvent(event_id="e4", action=ActionKind.FREEZE)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="e5", action=ActionKind.UNFREEZE, amount_cents=1),
            )


class TestDisbursementsAndAutoClose:
    def test_partial_release_and_refund_to_closed(self) -> None:
        l0 = open_escrow(1_000)
        l1 = apply_escrow_event(
            l0, EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=600)
        )
        assert l1.held_cents == 400
        assert l1.released_cents == 600
        assert l1.refunded_cents == 0
        assert l1.state is EscrowState.FUNDED

        l2 = apply_escrow_event(
            l1, EscrowEvent(event_id="r2", action=ActionKind.REFUND, amount_cents=400)
        )
        assert l2.held_cents == 0
        assert l2.released_cents == 600
        assert l2.refunded_cents == 400
        assert l2.state is EscrowState.CLOSED
        assert l2.held_cents + l2.released_cents + l2.refunded_cents == 1_000

    def test_reject_invalid_disbursement_amounts_and_frozen_disbursement(self) -> None:
        funded = open_escrow(500)
        for action in (ActionKind.RELEASE, ActionKind.REFUND):
            with pytest.raises(ValueError):
                apply_escrow_event(
                    funded, EscrowEvent(event_id="z1", action=action, amount_cents=0)
                )
            with pytest.raises(ValueError):
                apply_escrow_event(
                    funded, EscrowEvent(event_id="o1", action=action, amount_cents=501)
                )

        frozen = apply_escrow_event(
            funded, EscrowEvent(event_id="f1", action=ActionKind.FREEZE)
        )
        for action in (ActionKind.RELEASE, ActionKind.REFUND):
            with pytest.raises(ValueError):
                apply_escrow_event(
                    frozen, EscrowEvent(event_id="d1", action=action, amount_cents=100)
                )


class TestIdempotencyAndTerminalState:
    def test_idempotent_duplicate_event_in_all_states(self) -> None:
        l0 = open_escrow(1_000)
        e_rel = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=300)
        l1 = apply_escrow_event(l0, e_rel)
        assert apply_escrow_event(l1, e_rel) is l1

        e_frz = EscrowEvent(event_id="e2", action=ActionKind.FREEZE)
        l2 = apply_escrow_event(l1, e_frz)
        assert apply_escrow_event(l2, e_frz) is l2

        e_unf = EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE)
        l3 = apply_escrow_event(l2, e_unf)
        e_ref = EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=700)
        l4 = apply_escrow_event(l3, e_ref)
        assert l4.state is EscrowState.CLOSED
        assert apply_escrow_event(l4, e_ref) is l4
        assert apply_escrow_event(l4, e_frz) is l4
        assert l4.applied_event_ids == ("e1", "e2", "e3", "e4")

    @pytest.mark.parametrize("action", list(ActionKind))
    def test_unseen_event_on_closed_ledger_raises(self, action: ActionKind) -> None:
        l0 = open_escrow(500)
        closed = apply_escrow_event(
            l0, EscrowEvent(event_id="close1", action=ActionKind.RELEASE, amount_cents=500)
        )
        amount = 0 if action in (ActionKind.FREEZE, ActionKind.UNFREEZE) else 10
        with pytest.raises(ValueError):
            apply_escrow_event(
                closed, EscrowEvent(event_id="unseen", action=action, amount_cents=amount)
            )


class TestBatchReconciliation:
    def test_empty_batch_returns_fresh_funded_ledger(self) -> None:
        ledger = replay_escrow_batch(1_000, ())
        assert ledger == open_escrow(1_000)

    def test_deterministic_batch_with_duplicates_to_closed(self) -> None:
        events = (
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE),
            EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=300),
            EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=300),
            EscrowEvent(event_id="rf1", action=ActionKind.REFUND, amount_cents=700),
        )
        ledger = replay_escrow_batch(1_000, events)
        assert ledger.state is EscrowState.CLOSED
        assert ledger.held_cents == 0
        assert ledger.released_cents == 300
        assert ledger.refunded_cents == 700
        assert ledger.applied_event_ids == ("f1", "u1", "r1", "rf1")

    def test_invalid_event_in_batch_raises_immediately(self) -> None:
        events = (
            EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=400),
            EscrowEvent(event_id="r2", action=ActionKind.REFUND, amount_cents=700),
        )
        with pytest.raises(ValueError):
            replay_escrow_batch(1_000, events)
