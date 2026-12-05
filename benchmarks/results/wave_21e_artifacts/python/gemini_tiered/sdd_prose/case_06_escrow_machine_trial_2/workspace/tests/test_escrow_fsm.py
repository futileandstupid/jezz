from __future__ import annotations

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
    def test_valid_escrow_event_and_immutability(self) -> None:
        event = EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=500)
        assert event.event_id == "ev-1"
        assert event.action is ActionKind.RELEASE
        assert event.amount_cents == 500
        with pytest.raises(ValidationError):
            event.amount_cents = 100  # type: ignore[misc]

    def test_escrow_event_default_amount_and_extra_forbid(self) -> None:
        event = EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE)
        assert event.amount_cents == 0

        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {"event_id": "ev-1", "action": "freeze", "amount_cents": 0, "extra_field": 1}
            )

    @pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
    def test_escrow_event_rejects_empty_or_whitespace_id(self, bad_id: str) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id=bad_id, action=ActionKind.FREEZE)

    @pytest.mark.parametrize("bad_amount", [-1, 10.0, 10.5, True, False, "10"])
    def test_escrow_event_rejects_invalid_amount(self, bad_amount: Any) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=bad_amount)

    def test_escrow_ledger_rejects_extra_and_immutability(self) -> None:
        ledger = open_escrow(1000)
        with pytest.raises(ValidationError):
            ledger.held_cents = 0  # type: ignore[misc]
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    "principal_cents": 1000,
                    "held_cents": 1000,
                    "released_cents": 0,
                    "refunded_cents": 0,
                    "state": "funded",
                    "unknown": 42,
                }
            )

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"principal_cents": 0, "held_cents": 0, "released_cents": 0, "refunded_cents": 0, "state": EscrowState.CLOSED},
            {"principal_cents": -100, "held_cents": -100, "released_cents": 0, "refunded_cents": 0, "state": EscrowState.FUNDED},
            {"principal_cents": 100.0, "held_cents": 100, "released_cents": 0, "refunded_cents": 0, "state": EscrowState.FUNDED},
            {"principal_cents": True, "held_cents": 1, "released_cents": 0, "refunded_cents": 0, "state": EscrowState.FUNDED},
            {"principal_cents": 1000, "held_cents": 500, "released_cents": 400, "refunded_cents": 0, "state": EscrowState.FUNDED},
            {"principal_cents": 1000, "held_cents": 0, "released_cents": 1000, "refunded_cents": 0, "state": EscrowState.FUNDED},
            {"principal_cents": 1000, "held_cents": 0, "released_cents": 1000, "refunded_cents": 0, "state": EscrowState.FROZEN},
            {"principal_cents": 1000, "held_cents": 100, "released_cents": 900, "refunded_cents": 0, "state": EscrowState.CLOSED},
        ],
    )
    def test_escrow_ledger_invariants_rejected(self, kwargs: dict[str, Any]) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger(**kwargs)


class TestOpenEscrow:
    def test_open_valid_escrow(self) -> None:
        ledger = open_escrow(10000)
        assert ledger.principal_cents == 10000
        assert ledger.held_cents == 10000
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state is EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize("bad_principal", [0, -500, 100.0, 10.5, True, False, "100"])
    def test_open_invalid_principal(self, bad_principal: Any) -> None:
        with pytest.raises(ValueError):
            open_escrow(bad_principal)


class TestFreezeUnfreeze:
    def test_freeze_and_unfreeze_funded_escrow(self) -> None:
        ledger = open_escrow(5000)
        frozen = apply_escrow_event(
            ledger, EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=0)
        )
        assert frozen.state is EscrowState.FROZEN
        assert frozen.held_cents == 5000
        assert frozen.released_cents == 0
        assert frozen.refunded_cents == 0
        assert frozen.applied_event_ids == ("ev-1",)

        unfrozen = apply_escrow_event(
            frozen, EscrowEvent(event_id="ev-2", action=ActionKind.UNFREEZE, amount_cents=0)
        )
        assert unfrozen.state is EscrowState.FUNDED
        assert unfrozen.held_cents == 5000
        assert unfrozen.applied_event_ids == ("ev-1", "ev-2")

    def test_reject_freeze_with_nonzero_amount(self) -> None:
        ledger = open_escrow(5000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                ledger, EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=100)
            )

    def test_reject_unfreeze_while_funded(self) -> None:
        ledger = open_escrow(5000)
        with pytest.raises(ValueError):
            apply_escrow_event(
                ledger, EscrowEvent(event_id="ev-1", action=ActionKind.UNFREEZE, amount_cents=0)
            )

    def test_reject_freeze_while_frozen_and_unfreeze_with_nonzero_amount(self) -> None:
        frozen = apply_escrow_event(
            open_escrow(5000),
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=0),
        )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen, EscrowEvent(event_id="ev-2", action=ActionKind.FREEZE, amount_cents=0)
            )
        with pytest.raises(ValueError):
            apply_escrow_event(
                frozen, EscrowEvent(event_id="ev-3", action=ActionKind.UNFREEZE, amount_cents=1)
            )


class TestReleaseRefund:
    def test_partial_release_and_refund_closing_escrow(self) -> None:
        ledger = open_escrow(10000)
        after_release = apply_escrow_event(
            ledger, EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=6000)
        )
        assert after_release.held_cents == 4000
        assert after_release.released_cents == 6000
        assert after_release.refunded_cents == 0
        assert after_release.state is EscrowState.FUNDED
        assert after_release.applied_event_ids == ("ev-1",)

        after_refund = apply_escrow_event(
            after_release, EscrowEvent(event_id="ev-2", action=ActionKind.REFUND, amount_cents=4000)
        )
        assert after_refund.held_cents == 0
        assert after_refund.released_cents == 6000
        assert after_refund.refunded_cents == 4000
        assert after_refund.state is EscrowState.CLOSED
        assert after_refund.applied_event_ids == ("ev-1", "ev-2")

    def test_full_release_closes_escrow(self) -> None:
        closed = apply_escrow_event(
            open_escrow(2500),
            EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=2500),
        )
        assert closed.state is EscrowState.CLOSED
        assert closed.held_cents == 0
        assert closed.released_cents == 2500

    def test_full_refund_closes_escrow(self) -> None:
        closed = apply_escrow_event(
            open_escrow(2500),
            EscrowEvent(event_id="ev-1", action=ActionKind.REFUND, amount_cents=2500),
        )
        assert closed.state is EscrowState.CLOSED
        assert closed.held_cents == 0
        assert closed.refunded_cents == 2500

    @pytest.mark.parametrize("action", [ActionKind.RELEASE, ActionKind.REFUND])
    @pytest.mark.parametrize("amount", [0, 2001])
    def test_reject_invalid_disbursement_amounts(self, action: ActionKind, amount: int) -> None:
        ledger = open_escrow(2000)
        with pytest.raises(ValueError):
            apply_escrow_event(ledger, EscrowEvent(event_id="ev-1", action=action, amount_cents=amount))

    @pytest.mark.parametrize("action", [ActionKind.RELEASE, ActionKind.REFUND])
    def test_reject_disbursement_while_frozen(self, action: ActionKind) -> None:
        frozen = apply_escrow_event(
            open_escrow(2000),
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=0),
        )
        with pytest.raises(ValueError):
            apply_escrow_event(frozen, EscrowEvent(event_id="ev-2", action=action, amount_cents=500))


class TestIdempotencyAndClosedState:
    def test_idempotent_duplicate_in_funded_frozen_and_closed(self) -> None:
        e1 = EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=300)
        funded = apply_escrow_event(open_escrow(1000), e1)
        assert apply_escrow_event(funded, e1) == funded

        e2 = EscrowEvent(event_id="ev-2", action=ActionKind.FREEZE, amount_cents=0)
        frozen = apply_escrow_event(funded, e2)
        assert apply_escrow_event(frozen, e1) == frozen
        assert apply_escrow_event(frozen, e2) == frozen

        e3 = EscrowEvent(event_id="ev-3", action=ActionKind.UNFREEZE, amount_cents=0)
        e4 = EscrowEvent(event_id="ev-4", action=ActionKind.REFUND, amount_cents=700)
        unfrozen = apply_escrow_event(frozen, e3)
        closed = apply_escrow_event(unfrozen, e4)
        assert closed.state is EscrowState.CLOSED
        assert apply_escrow_event(closed, e1) == closed
        assert apply_escrow_event(closed, e4) == closed

    @pytest.mark.parametrize(
        "action,amount",
        [
            (ActionKind.RELEASE, 100),
            (ActionKind.REFUND, 100),
            (ActionKind.FREEZE, 0),
            (ActionKind.UNFREEZE, 0),
        ],
    )
    def test_reject_unseen_event_in_closed_state(self, action: ActionKind, amount: int) -> None:
        closed = apply_escrow_event(
            open_escrow(1000),
            EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=1000),
        )
        with pytest.raises(ValueError):
            apply_escrow_event(closed, EscrowEvent(event_id="ev-2", action=action, amount_cents=amount))


class TestBatchReconciler:
    def test_replay_empty_batch(self) -> None:
        ledger = replay_escrow_batch(1000, ())
        assert ledger == open_escrow(1000)

    def test_replay_batch_with_duplicates_to_closed(self) -> None:
        events = (
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="ev-2", action=ActionKind.UNFREEZE, amount_cents=0),
            EscrowEvent(event_id="ev-3", action=ActionKind.RELEASE, amount_cents=400),
            EscrowEvent(event_id="ev-3", action=ActionKind.RELEASE, amount_cents=400),
            EscrowEvent(event_id="ev-4", action=ActionKind.REFUND, amount_cents=600),
            EscrowEvent(event_id="ev-4", action=ActionKind.REFUND, amount_cents=600),
        )
        result = replay_escrow_batch(1000, events)
        assert result.state is EscrowState.CLOSED
        assert result.principal_cents == 1000
        assert result.held_cents == 0
        assert result.released_cents == 400
        assert result.refunded_cents == 600
        assert result.applied_event_ids == ("ev-1", "ev-2", "ev-3", "ev-4")

    def test_replay_batch_propagates_value_error(self) -> None:
        with pytest.raises(ValueError):
            replay_escrow_batch(0, ())

        bad_events = (
            EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=0),
            EscrowEvent(event_id="ev-2", action=ActionKind.RELEASE, amount_cents=100),
        )
        with pytest.raises(ValueError):
            replay_escrow_batch(1000, bad_events)
