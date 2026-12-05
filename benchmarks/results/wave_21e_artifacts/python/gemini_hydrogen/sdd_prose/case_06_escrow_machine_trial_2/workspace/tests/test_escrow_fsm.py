"""Unit tests for the escrow_fsm package."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


class TestContracts:
    def test_escrow_event_valid_defaults(self) -> None:
        event = EscrowEvent(event_id="evt-1", action=ActionKind.FREEZE)
        assert event.event_id == "evt-1"
        assert event.action == ActionKind.FREEZE
        assert event.amount_cents == 0

    def test_escrow_event_rejects_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {"event_id": "evt-1", "action": "freeze", "unexpected": 123}
            )

    def test_escrow_event_rejects_empty_event_id(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="", action=ActionKind.FREEZE)

    @pytest.mark.parametrize("bad_amount", [-1, 10.5, True, "100"])
    def test_escrow_event_rejects_invalid_amount(self, bad_amount: object) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {"event_id": "evt-1", "action": "release", "amount_cents": bad_amount}
            )

    def test_escrow_ledger_rejects_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    "principal_cents": 100,
                    "held_cents": 100,
                    "released_cents": 0,
                    "refunded_cents": 0,
                    "state": "funded",
                    "extra_field": "bad",
                }
            )

    def test_escrow_ledger_rejects_non_positive_principal(self) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger(
                principal_cents=0,
                held_cents=0,
                released_cents=0,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )

    def test_escrow_ledger_rejects_conservation_mismatch(self) -> None:
        with pytest.raises(ValidationError, match="Conservation invariant violated"):
            EscrowLedger(
                principal_cents=1_000,
                held_cents=500,
                released_cents=400,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )


class TestOpenEscrow:
    def test_open_escrow_valid(self) -> None:
        ledger = open_escrow(10_000)
        assert ledger.principal_cents == 10_000
        assert ledger.held_cents == 10_000
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state == EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize("bad_principal", [0, -1, -500, True, False, 100.0, "100"])
    def test_open_escrow_rejects_invalid_principal(self, bad_principal: object) -> None:
        with pytest.raises(ValueError):
            open_escrow(bad_principal)  # type: ignore[arg-type]


class TestIdempotencyAndClosedGuard:
    def test_duplicate_event_id_is_idempotent_in_funded_state(self) -> None:
        ledger = open_escrow(1_000)
        evt = EscrowEvent(event_id="evt-1", action=ActionKind.RELEASE, amount_cents=400)
        after_first = apply_escrow_event(ledger, evt)
        after_dup = apply_escrow_event(after_first, evt)
        assert after_dup == after_first
        assert after_dup.applied_event_ids == ("evt-1",)

    def test_duplicate_event_id_is_idempotent_in_frozen_state(self) -> None:
        ledger = open_escrow(1_000)
        freeze_evt = EscrowEvent(event_id="evt-f", action=ActionKind.FREEZE)
        frozen = apply_escrow_event(ledger, freeze_evt)
        assert frozen.state == EscrowState.FROZEN
        after_dup = apply_escrow_event(frozen, freeze_evt)
        assert after_dup == frozen
        assert after_dup.applied_event_ids == ("evt-f",)

    def test_duplicate_event_id_is_idempotent_in_closed_state(self) -> None:
        ledger = open_escrow(1_000)
        close_evt = EscrowEvent(event_id="evt-c", action=ActionKind.RELEASE, amount_cents=1_000)
        closed = apply_escrow_event(ledger, close_evt)
        assert closed.state == EscrowState.CLOSED
        after_dup = apply_escrow_event(closed, close_evt)
        assert after_dup == closed
        assert after_dup.applied_event_ids == ("evt-c",)

    def test_unseen_event_rejected_when_closed(self) -> None:
        ledger = open_escrow(1_000)
        closed = apply_escrow_event(
            ledger,
            EscrowEvent(event_id="evt-1", action=ActionKind.REFUND, amount_cents=1_000),
        )
        assert closed.state == EscrowState.CLOSED
        with pytest.raises(ValueError, match="closed"):
            apply_escrow_event(
                closed,
                EscrowEvent(event_id="evt-2", action=ActionKind.FREEZE),
            )


class TestFreezeUnfreeze:
    def test_freeze_and_unfreeze_lifecycle(self) -> None:
        ledger = open_escrow(5_000)
        frozen = apply_escrow_event(
            ledger,
            EscrowEvent(event_id="evt-f", action=ActionKind.FREEZE, amount_cents=0),
        )
        assert frozen.state == EscrowState.FROZEN
        assert frozen.applied_event_ids == ("evt-f",)

        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id="evt-u", action=ActionKind.UNFREEZE, amount_cents=0),
        )
        assert unfrozen.state == EscrowState.FUNDED
        assert unfrozen.applied_event_ids == ("evt-f", "evt-u")

    def test_freeze_with_nonzero_amount_rejected(self) -> None:
        ledger = open_escrow(5_000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                ledger,
                EscrowEvent(event_id="evt-f", action=ActionKind.FREEZE, amount_cents=100),
            )

    def test_unfreeze_when_funded_rejected(self) -> None:
        ledger = open_escrow(5_000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                ledger,
                EscrowEvent(event_id="evt-u", action=ActionKind.UNFREEZE),
            )

    def test_freeze_when_frozen_rejected(self) -> None:
        frozen = apply_escrow_event(
            open_escrow(5_000),
            EscrowEvent(event_id="evt-f1", action=ActionKind.FREEZE),
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="evt-f2", action=ActionKind.FREEZE),
            )

    def test_unfreeze_with_nonzero_amount_rejected(self) -> None:
        frozen = apply_escrow_event(
            open_escrow(5_000),
            EscrowEvent(event_id="evt-f", action=ActionKind.FREEZE),
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="evt-u", action=ActionKind.UNFREEZE, amount_cents=1),
            )


class TestReleaseAndRefund:
    def test_partial_release_followed_by_full_refund_closes_escrow(self) -> None:
        ledger = open_escrow(10_000)
        after_rel = apply_escrow_event(
            ledger,
            EscrowEvent(event_id="evt-1", action=ActionKind.RELEASE, amount_cents=4_000),
        )
        assert after_rel.held_cents == 6_000
        assert after_rel.released_cents == 4_000
        assert after_rel.refunded_cents == 0
        assert after_rel.state == EscrowState.FUNDED

        after_ref = apply_escrow_event(
            after_rel,
            EscrowEvent(event_id="evt-2", action=ActionKind.REFUND, amount_cents=6_000),
        )
        assert after_ref.held_cents == 0
        assert after_ref.released_cents == 4_000
        assert after_ref.refunded_cents == 6_000
        assert after_ref.state == EscrowState.CLOSED
        assert after_ref.applied_event_ids == ("evt-1", "evt-2")

    @pytest.mark.parametrize("action", [ActionKind.RELEASE, ActionKind.REFUND])
    def test_zero_and_over_payout_rejected(self, action: ActionKind) -> None:
        ledger = open_escrow(500)
        with pytest.raises(ValueError):
            apply_escrow_event(
                ledger,
                EscrowEvent(event_id="evt-zero", action=action, amount_cents=0),
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                ledger,
                EscrowEvent(event_id="evt-over", action=action, amount_cents=501),
            )

    @pytest.mark.parametrize("action", [ActionKind.RELEASE, ActionKind.REFUND])
    def test_payout_when_frozen_rejected(self, action: ActionKind) -> None:
        frozen = apply_escrow_event(
            open_escrow(500),
            EscrowEvent(event_id="evt-f", action=ActionKind.FREEZE),
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id="evt-p", action=action, amount_cents=100),
            )


class TestReconciler:
    def test_replay_escrow_batch_deterministic(self) -> None:
        events = (
            EscrowEvent(event_id="evt-1", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="evt-2", action=ActionKind.UNFREEZE, amount_cents=0),
            EscrowEvent(event_id="evt-3", action=ActionKind.RELEASE, amount_cents=2_000),
            EscrowEvent(event_id="evt-3", action=ActionKind.RELEASE, amount_cents=2_000),
            EscrowEvent(event_id="evt-4", action=ActionKind.REFUND, amount_cents=3_000),
        )
        result = replay_escrow_batch(5_000, events)
        assert result.principal_cents == 5_000
        assert result.held_cents == 0
        assert result.released_cents == 2_000
        assert result.refunded_cents == 3_000
        assert result.state == EscrowState.CLOSED
        assert result.applied_event_ids == ("evt-1", "evt-2", "evt-3", "evt-4")

    def test_replay_empty_batch(self) -> None:
        result = replay_escrow_batch(1_234, ())
        assert result == open_escrow(1_234)

    def test_replay_propagates_invalid_event_error(self) -> None:
        events = (
            EscrowEvent(event_id="evt-1", action=ActionKind.FREEZE),
            EscrowEvent(event_id="evt-2", action=ActionKind.RELEASE, amount_cents=100),
        )
        with pytest.raises(ValueError):
            replay_escrow_batch(1_000, events)
