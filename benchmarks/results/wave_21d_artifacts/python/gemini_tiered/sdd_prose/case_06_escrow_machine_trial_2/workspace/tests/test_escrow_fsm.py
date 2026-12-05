"""Unit and acceptance tests for escrow_fsm."""

from __future__ import annotations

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
    """Tests for enums and Pydantic models in escrow_fsm.contracts (REQ-01..REQ-06)."""

    def test_enum_values(self) -> None:
        assert EscrowState.FUNDED.value == "funded"
        assert EscrowState.FROZEN.value == "frozen"
        assert EscrowState.CLOSED.value == "closed"
        assert ActionKind.RELEASE.value == "release"
        assert ActionKind.REFUND.value == "refund"
        assert ActionKind.FREEZE.value == "freeze"
        assert ActionKind.UNFREEZE.value == "unfreeze"

    def test_event_rejects_extra_fields_and_empty_id(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {
                    "event_id": "e1",
                    "action": "freeze",
                    "amount_cents": 0,
                    "unexpected": 1,
                }
            )
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="", action=ActionKind.FREEZE, amount_cents=0)

    def test_event_rejects_negative_bool_and_float_amounts(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=-1)
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {"event_id": "e1", "action": "release", "amount_cents": True}
            )
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {"event_id": "e1", "action": "release", "amount_cents": 100.0}
            )

    def test_ledger_rejects_extra_fields_and_non_strict_ints(self) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    "principal_cents": 100,
                    "held_cents": 100,
                    "released_cents": 0,
                    "refunded_cents": 0,
                    "state": "funded",
                    "extra": "nope",
                }
            )
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    "principal_cents": True,
                    "held_cents": 1,
                    "released_cents": 0,
                    "refunded_cents": 0,
                    "state": "funded",
                }
            )
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    "principal_cents": 100.0,
                    "held_cents": 100,
                    "released_cents": 0,
                    "refunded_cents": 0,
                    "state": "funded",
                }
            )

    def test_ledger_enforces_conservation_invariant(self) -> None:
        with pytest.raises(ValidationError, match="Cent conservation invariant violated"):
            EscrowLedger(
                principal_cents=1_000,
                held_cents=500,
                released_cents=400,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )

    def test_models_are_frozen(self) -> None:
        event = EscrowEvent(event_id="e1", action=ActionKind.FREEZE)
        ledger = open_escrow(1_000)
        with pytest.raises(ValidationError):
            event.amount_cents = 5  # type: ignore[misc]
        with pytest.raises(ValidationError):
            ledger.held_cents = 0  # type: ignore[misc]


class TestOpenEscrow:
    """Tests for open_escrow (REQ-07, REQ-08)."""

    def test_open_escrow_valid(self) -> None:
        ledger = open_escrow(10_000)
        assert ledger.principal_cents == 10_000
        assert ledger.held_cents == 10_000
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state == EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize("bad_principal", [0, -500, True, False, 100.0, "100"])
    def test_open_escrow_rejects_invalid_principal(self, bad_principal: object) -> None:
        with pytest.raises(ValueError):
            open_escrow(bad_principal)  # type: ignore[arg-type]


class TestApplyEscrowEvent:
    """Tests for apply_escrow_event (REQ-09..REQ-15)."""

    def test_partial_release_and_final_refund_closes_ledger(self) -> None:
        initial = open_escrow(10_000)
        after_release = apply_escrow_event(
            initial,
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=4_000),
        )
        assert after_release.held_cents == 6_000
        assert after_release.released_cents == 4_000
        assert after_release.refunded_cents == 0
        assert after_release.state == EscrowState.FUNDED
        assert after_release.applied_event_ids == ("e1",)
        assert initial.held_cents == 10_000
        assert initial.applied_event_ids == ()

        after_refund = apply_escrow_event(
            after_release,
            EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=6_000),
        )
        assert after_refund.held_cents == 0
        assert after_refund.released_cents == 4_000
        assert after_refund.refunded_cents == 6_000
        assert after_refund.state == EscrowState.CLOSED
        assert after_refund.applied_event_ids == ("e1", "e2")

    def test_full_release_closes_ledger(self) -> None:
        ledger = open_escrow(2_500)
        closed = apply_escrow_event(
            ledger,
            EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=2_500),
        )
        assert closed.held_cents == 0
        assert closed.released_cents == 2_500
        assert closed.state == EscrowState.CLOSED

    def test_freeze_and_unfreeze_cycle(self) -> None:
        funded = open_escrow(5_000)
        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0),
        )
        assert frozen.state == EscrowState.FROZEN
        assert frozen.held_cents == 5_000
        assert frozen.applied_event_ids == ("f1",)

        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
        )
        assert unfrozen.state == EscrowState.FUNDED
        assert unfrozen.held_cents == 5_000
        assert unfrozen.applied_event_ids == ("f1", "u1")

    def test_duplicate_event_id_is_idempotent_across_all_states(self) -> None:
        funded = open_escrow(5_000)
        e1 = EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=1_000)
        after_e1 = apply_escrow_event(funded, e1)
        assert apply_escrow_event(after_e1, e1) == after_e1

        f1 = EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)
        frozen = apply_escrow_event(after_e1, f1)
        assert apply_escrow_event(frozen, f1) == frozen
        assert apply_escrow_event(frozen, e1) == frozen

        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0),
        )
        e2 = EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=4_000)
        closed = apply_escrow_event(unfrozen, e2)
        assert closed.state == EscrowState.CLOSED
        assert apply_escrow_event(closed, e2) == closed
        assert apply_escrow_event(closed, f1) == closed

    @pytest.mark.parametrize("action", list(ActionKind))
    def test_unseen_event_rejected_when_closed(self, action: ActionKind) -> None:
        closed = apply_escrow_event(
            open_escrow(1_000),
            EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=1_000),
        )
        amount = 0 if action in (ActionKind.FREEZE, ActionKind.UNFREEZE) else 100
        with pytest.raises(ValueError):
            apply_escrow_event(
                closed,
                EscrowEvent(event_id="unseen", action=action, amount_cents=amount),
            )

    def test_invalid_transitions_and_amounts_raise_value_error(self) -> None:
        funded = open_escrow(1_000)
        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id="f1", action=ActionKind.FREEZE),
        )

        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="x1", action=ActionKind.RELEASE, amount_cents=100),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="x2", action=ActionKind.REFUND, amount_cents=100),
            )

        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="x3", action=ActionKind.FREEZE),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="x4", action=ActionKind.UNFREEZE),
            )

        with pytest.raises(ValueError):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id="x5", action=ActionKind.FREEZE, amount_cents=1),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="x6", action=ActionKind.UNFREEZE, amount_cents=1),
            )

        for action in (ActionKind.RELEASE, ActionKind.REFUND):
            with pytest.raises(ValueError):
                apply_escrow_event(
                    funded,
                    EscrowEvent(event_id=f"zero_{action.value}", action=action, amount_cents=0),
                )
            with pytest.raises(ValueError):
                apply_escrow_event(
                    funded,
                    EscrowEvent(event_id=f"over_{action.value}", action=action, amount_cents=1_001),
                )


class TestReplayEscrowBatch:
    """Tests for replay_escrow_batch (REQ-16..REQ-18)."""

    def test_empty_batch_returns_funded_ledger(self) -> None:
        ledger = replay_escrow_batch(5_000, ())
        assert ledger == open_escrow(5_000)

    def test_mixed_events_with_duplicates_reconcile_deterministically(self) -> None:
        events = (
            EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0),
            EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=3_000),
            EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=3_000),
            EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7_000),
            EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7_000),
        )
        ledger = replay_escrow_batch(10_000, events)
        assert ledger.state == EscrowState.CLOSED
        assert ledger.held_cents == 0
        assert ledger.released_cents == 3_000
        assert ledger.refunded_cents == 7_000
        assert ledger.applied_event_ids == ("e1", "e2", "e3", "e4")

    def test_invalid_event_mid_batch_propagates_value_error(self) -> None:
        events = (
            EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="e2", action=ActionKind.RELEASE, amount_cents=500),
        )
        with pytest.raises(ValueError):
            replay_escrow_batch(10_000, events)
