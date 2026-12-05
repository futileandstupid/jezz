"""Unit tests for the escrow_fsm package."""

import pytest
from pydantic import ValidationError

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


class TestContracts:
    """Tests for EscrowState, ActionKind, EscrowEvent, and EscrowLedger."""

    def test_enum_values(self) -> None:
        assert EscrowState.FUNDED.value == 'funded'
        assert EscrowState.FROZEN.value == 'frozen'
        assert EscrowState.CLOSED.value == 'closed'
        assert ActionKind.RELEASE.value == 'release'
        assert ActionKind.REFUND.value == 'refund'
        assert ActionKind.FREEZE.value == 'freeze'
        assert ActionKind.UNFREEZE.value == 'unfreeze'

    def test_event_defaults_and_immutability(self) -> None:
        event = EscrowEvent(event_id='e1', action=ActionKind.FREEZE)
        assert event.amount_cents == 0
        with pytest.raises(ValidationError):
            event.amount_cents = 10  # type: ignore[misc]

    def test_event_rejects_extra_fields_and_empty_id(self) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {'event_id': 'e1', 'action': 'freeze', 'extra_field': 1}
            )
        with pytest.raises(ValidationError):
            EscrowEvent(event_id='', action=ActionKind.FREEZE)
        with pytest.raises(ValidationError):
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=-1)

    @pytest.mark.parametrize('bad_amount', [True, False, 10.0, '10'])
    def test_event_rejects_non_strict_int_amounts(self, bad_amount: object) -> None:
        with pytest.raises(ValidationError):
            EscrowEvent.model_validate(
                {'event_id': 'e1', 'action': 'release', 'amount_cents': bad_amount}
            )

    @pytest.mark.parametrize('bad_value', [True, 100.0, '100'])
    def test_ledger_rejects_non_strict_int_balances(self, bad_value: object) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    'principal_cents': bad_value,
                    'held_cents': 100,
                    'released_cents': 0,
                    'refunded_cents': 0,
                    'state': 'funded',
                }
            )

    def test_ledger_rejects_conservation_violation(self) -> None:
        with pytest.raises(ValidationError, match='Cent conservation violated'):
            EscrowLedger(
                principal_cents=1000,
                held_cents=500,
                released_cents=400,
                refunded_cents=0,
                state=EscrowState.FUNDED,
            )

    def test_ledger_rejects_closed_with_positive_held(self) -> None:
        with pytest.raises(ValidationError, match='CLOSED ledger must have held_cents == 0'):
            EscrowLedger(
                principal_cents=1000,
                held_cents=100,
                released_cents=900,
                refunded_cents=0,
                state=EscrowState.CLOSED,
            )

    @pytest.mark.parametrize('state', [EscrowState.FUNDED, EscrowState.FROZEN])
    def test_ledger_rejects_non_closed_with_zero_held(self, state: EscrowState) -> None:
        with pytest.raises(ValidationError, match='must have held_cents > 0'):
            EscrowLedger(
                principal_cents=1000,
                held_cents=0,
                released_cents=1000,
                refunded_cents=0,
                state=state,
            )

    def test_ledger_rejects_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            EscrowLedger.model_validate(
                {
                    'principal_cents': 100,
                    'held_cents': 100,
                    'released_cents': 0,
                    'refunded_cents': 0,
                    'state': 'funded',
                    'unexpected': 42,
                }
            )


class TestOpenEscrow:
    """Tests for open_escrow."""

    def test_open_valid_escrow(self) -> None:
        ledger = open_escrow(10000)
        assert ledger.principal_cents == 10000
        assert ledger.held_cents == 10000
        assert ledger.released_cents == 0
        assert ledger.refunded_cents == 0
        assert ledger.state is EscrowState.FUNDED
        assert ledger.applied_event_ids == ()

    @pytest.mark.parametrize('invalid_principal', [0, -500, True, False, 100.0, '100'])
    def test_open_escrow_rejects_invalid_principal(self, invalid_principal: object) -> None:
        with pytest.raises(ValueError):
            open_escrow(invalid_principal)  # type: ignore[arg-type]


class TestApplyEscrowEvent:
    """Tests for apply_escrow_event."""

    def test_partial_release_and_final_refund_closes_escrow(self) -> None:
        ledger = open_escrow(1000)
        ledger = apply_escrow_event(
            ledger,
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=400),
        )
        assert ledger.held_cents == 600
        assert ledger.released_cents == 400
        assert ledger.refunded_cents == 0
        assert ledger.state is EscrowState.FUNDED
        assert ledger.applied_event_ids == ('e1',)

        ledger = apply_escrow_event(
            ledger,
            EscrowEvent(event_id='e2', action=ActionKind.REFUND, amount_cents=600),
        )
        assert ledger.held_cents == 0
        assert ledger.released_cents == 400
        assert ledger.refunded_cents == 600
        assert ledger.state is EscrowState.CLOSED
        assert ledger.applied_event_ids == ('e1', 'e2')

    def test_final_release_closes_escrow(self) -> None:
        ledger = open_escrow(500)
        closed = apply_escrow_event(
            ledger,
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=500),
        )
        assert closed.held_cents == 0
        assert closed.released_cents == 500
        assert closed.state is EscrowState.CLOSED

    def test_freeze_and_unfreeze_cycle(self) -> None:
        ledger = open_escrow(500)
        frozen = apply_escrow_event(
            ledger,
            EscrowEvent(event_id='f1', action=ActionKind.FREEZE, amount_cents=0),
        )
        assert frozen.state is EscrowState.FROZEN
        assert frozen.held_cents == 500
        assert frozen.applied_event_ids == ('f1',)

        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id='u1', action=ActionKind.UNFREEZE, amount_cents=0),
        )
        assert unfrozen.state is EscrowState.FUNDED
        assert unfrozen.held_cents == 500
        assert unfrozen.applied_event_ids == ('f1', 'u1')

    @pytest.mark.parametrize(
        'event',
        [
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=100),
            EscrowEvent(event_id='e2', action=ActionKind.REFUND, amount_cents=100),
            EscrowEvent(event_id='e3', action=ActionKind.FREEZE, amount_cents=0),
        ],
    )
    def test_reject_disallowed_actions_while_frozen(self, event: EscrowEvent) -> None:
        frozen = apply_escrow_event(
            open_escrow(500),
            EscrowEvent(event_id='f1', action=ActionKind.FREEZE),
        )
        with pytest.raises(ValueError, match='Disallowed transition'):
            apply_escrow_event(frozen, event)

    def test_reject_unfreeze_while_funded(self) -> None:
        ledger = open_escrow(500)
        with pytest.raises(ValueError, match='Disallowed transition'):
            apply_escrow_event(
                ledger,
                EscrowEvent(event_id='u1', action=ActionKind.UNFREEZE),
            )

    def test_reject_nonzero_amount_on_freeze_and_unfreeze(self) -> None:
        funded = open_escrow(500)
        with pytest.raises(ValueError, match='amount_cents == 0'):
            apply_escrow_event(
                funded,
                EscrowEvent(event_id='f1', action=ActionKind.FREEZE, amount_cents=100),
            )
        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id='f1', action=ActionKind.FREEZE),
        )
        with pytest.raises(ValueError, match='amount_cents == 0'):
            apply_escrow_event(
                frozen,
                EscrowEvent(event_id='u1', action=ActionKind.UNFREEZE, amount_cents=100),
            )

    @pytest.mark.parametrize('action', [ActionKind.RELEASE, ActionKind.REFUND])
    @pytest.mark.parametrize('bad_amount', [0, 501])
    def test_reject_out_of_range_disbursement_amounts(
        self,
        action: ActionKind,
        bad_amount: int,
    ) -> None:
        ledger = open_escrow(500)
        with pytest.raises(ValueError, match='amount_cents must be in'):
            apply_escrow_event(
                ledger,
                EscrowEvent(event_id='d1', action=action, amount_cents=bad_amount),
            )

    def test_idempotency_across_all_states(self) -> None:
        # FUNDED state
        funded = apply_escrow_event(
            open_escrow(1000),
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=200),
        )
        assert apply_escrow_event(
            funded,
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=200),
        ) == funded

        # FROZEN state
        frozen = apply_escrow_event(
            funded,
            EscrowEvent(event_id='f1', action=ActionKind.FREEZE),
        )
        assert apply_escrow_event(
            frozen,
            EscrowEvent(event_id='f1', action=ActionKind.FREEZE),
        ) == frozen

        # CLOSED state
        unfrozen = apply_escrow_event(
            frozen,
            EscrowEvent(event_id='u1', action=ActionKind.UNFREEZE),
        )
        closed = apply_escrow_event(
            unfrozen,
            EscrowEvent(event_id='e2', action=ActionKind.REFUND, amount_cents=800),
        )
        assert closed.state is EscrowState.CLOSED
        assert apply_escrow_event(
            closed,
            EscrowEvent(event_id='e2', action=ActionKind.REFUND, amount_cents=800),
        ) == closed
        assert apply_escrow_event(
            closed,
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=200),
        ) == closed

    @pytest.mark.parametrize('action', list(ActionKind))
    def test_reject_unseen_event_on_closed_ledger(self, action: ActionKind) -> None:
        closed = apply_escrow_event(
            open_escrow(500),
            EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=500),
        )
        amount = 100 if action in (ActionKind.RELEASE, ActionKind.REFUND) else 0
        with pytest.raises(ValueError, match='Disallowed transition'):
            apply_escrow_event(
                closed,
                EscrowEvent(event_id='e2', action=action, amount_cents=amount),
            )


class TestReplayEscrowBatch:
    """Tests for replay_escrow_batch."""

    def test_empty_batch_returns_funded_ledger(self) -> None:
        ledger = replay_escrow_batch(2500, ())
        assert ledger == open_escrow(2500)

    def test_mixed_batch_with_duplicates(self) -> None:
        events = (
            EscrowEvent(event_id='e1', action=ActionKind.FREEZE),
            EscrowEvent(event_id='e1', action=ActionKind.FREEZE),
            EscrowEvent(event_id='e2', action=ActionKind.UNFREEZE),
            EscrowEvent(event_id='e3', action=ActionKind.RELEASE, amount_cents=300),
            EscrowEvent(event_id='e3', action=ActionKind.RELEASE, amount_cents=300),
            EscrowEvent(event_id='e4', action=ActionKind.REFUND, amount_cents=700),
            EscrowEvent(event_id='e4', action=ActionKind.REFUND, amount_cents=700),
        )
        result = replay_escrow_batch(1000, events)
        assert result.state is EscrowState.CLOSED
        assert result.held_cents == 0
        assert result.released_cents == 300
        assert result.refunded_cents == 700
        assert result.applied_event_ids == ('e1', 'e2', 'e3', 'e4')

    def test_batch_propagates_value_error_immediately(self) -> None:
        events = (
            EscrowEvent(event_id='e1', action=ActionKind.FREEZE),
            EscrowEvent(event_id='e2', action=ActionKind.RELEASE, amount_cents=100),
        )
        with pytest.raises(ValueError, match='Disallowed transition'):
            replay_escrow_batch(1000, events)
