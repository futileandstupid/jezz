"""Falsification tests for escrow milestone state machine invariants."""

import icontract
import pytest
from hypothesis import given, strategies as st

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow


_ERROR_TYPES = (ValueError, TypeError, icontract.ViolationError)


def _assert_ledger_invariants(ledger: EscrowLedger) -> None:
    """Verify principal conservation and closed-state zero-held invariant."""
    total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    assert total == ledger.principal_cents
    assert (ledger.state == EscrowState.CLOSED) == (ledger.held_cents == 0)


def _draw_valid_event(
    ledger: EscrowLedger, data: st.DataObject, event_id: str
) -> EscrowEvent:
    """Draw a valid next event for the current non-closed escrow state."""
    if ledger.state == EscrowState.FROZEN:
        return EscrowEvent(event_id=event_id, action=ActionKind.UNFREEZE, amount_cents=0)
    action = data.draw(
        st.sampled_from((ActionKind.RELEASE, ActionKind.REFUND, ActionKind.FREEZE))
    )
    if action == ActionKind.FREEZE:
        return EscrowEvent(event_id=event_id, action=ActionKind.FREEZE, amount_cents=0)
    amount = data.draw(st.integers(min_value=1, max_value=ledger.held_cents))
    return EscrowEvent(event_id=event_id, action=action, amount_cents=amount)


@given(
    principal_cents=st.integers(min_value=1, max_value=1_000_000),
    data=st.data(),
)
def test_escrow_conserves_principal(principal_cents: int, data: st.DataObject) -> None:
    """INV-001: Every reachable EscrowLedger conserves principal and closed invariant."""
    ledger = open_escrow(principal_cents)
    _assert_ledger_invariants(ledger)
    assert ledger.state.value == "funded"
    assert ledger.held_cents == principal_cents

    steps = data.draw(st.integers(min_value=0, max_value=20))
    events: list[EscrowEvent] = []
    for idx in range(steps):
        if ledger.state == EscrowState.CLOSED:
            break
        event = _draw_valid_event(ledger, data, f"evt-{idx}")
        ledger = apply_escrow_event(ledger, event)
        _assert_ledger_invariants(ledger)
        events.append(event)

    replayed = replay_escrow_batch(principal_cents, tuple(events))
    _assert_ledger_invariants(replayed)
    assert replayed == ledger


def _assert_duplicate_idempotent_across_states(
    principal_cents: int, first_release: int
) -> None:
    """Verify duplicate event_ids return the ledger unchanged in all states."""
    ledger = open_escrow(principal_cents)
    ev_release = EscrowEvent(
        event_id="dup-1", action=ActionKind.RELEASE, amount_cents=first_release
    )
    funded_after = apply_escrow_event(ledger, ev_release)
    assert apply_escrow_event(funded_after, ev_release) == funded_after
    if funded_after.state == EscrowState.CLOSED:
        return

    ev_freeze = EscrowEvent(event_id="dup-freeze", action=ActionKind.FREEZE)
    frozen = apply_escrow_event(funded_after, ev_freeze)
    assert apply_escrow_event(frozen, ev_release) == frozen
    assert apply_escrow_event(frozen, ev_freeze) == frozen

    ev_unfreeze = EscrowEvent(event_id="dup-unfreeze", action=ActionKind.UNFREEZE)
    unfrozen = apply_escrow_event(frozen, ev_unfreeze)
    ev_close = EscrowEvent(
        event_id="dup-close",
        action=ActionKind.REFUND,
        amount_cents=unfrozen.held_cents,
    )
    closed = apply_escrow_event(unfrozen, ev_close)
    assert closed.state.value == "closed"
    assert apply_escrow_event(closed, ev_release) == closed
    assert apply_escrow_event(closed, ev_close) == closed

    batch = (ev_release, ev_release, ev_freeze, ev_freeze, ev_unfreeze, ev_close, ev_close)
    assert replay_escrow_batch(principal_cents, batch) == closed


def _assert_invalid_state_and_amount_errors(principal_cents: int) -> None:
    """Verify payouts when FROZEN/CLOSED and invalid amounts raise errors."""
    ledger = open_escrow(principal_cents)
    with pytest.raises(_ERROR_TYPES):
        open_escrow(0)
    with pytest.raises(_ERROR_TYPES):
        apply_escrow_event(
            ledger, EscrowEvent(event_id="bad-zero", action=ActionKind.RELEASE, amount_cents=0)
        )
    with pytest.raises(_ERROR_TYPES):
        apply_escrow_event(
            ledger,
            EscrowEvent(
                event_id="bad-over",
                action=ActionKind.REFUND,
                amount_cents=principal_cents + 1,
            ),
        )
    with pytest.raises(_ERROR_TYPES):
        apply_escrow_event(
            ledger, EscrowEvent(event_id="bad-freeze", action=ActionKind.FREEZE, amount_cents=1)
        )

    frozen = apply_escrow_event(
        ledger, EscrowEvent(event_id="f-1", action=ActionKind.FREEZE)
    )
    with pytest.raises(_ERROR_TYPES):
        apply_escrow_event(
            frozen, EscrowEvent(event_id="p-frozen", action=ActionKind.RELEASE, amount_cents=1)
        )

    unfrozen = apply_escrow_event(
        frozen, EscrowEvent(event_id="u-1", action=ActionKind.UNFREEZE)
    )
    closed = apply_escrow_event(
        unfrozen,
        EscrowEvent(event_id="c-1", action=ActionKind.RELEASE, amount_cents=principal_cents),
    )
    with pytest.raises(_ERROR_TYPES):
        apply_escrow_event(
            closed, EscrowEvent(event_id="p-closed", action=ActionKind.REFUND, amount_cents=1)
        )
    with pytest.raises(_ERROR_TYPES):
        apply_escrow_event(
            closed, EscrowEvent(event_id="f-closed", action=ActionKind.FREEZE)
        )


@given(
    principal_cents=st.integers(min_value=1, max_value=1_000_000),
    data=st.data(),
)
def test_duplicate_event_idempotency(principal_cents: int, data: st.DataObject) -> None:
    """INV-002: Duplicate event_ids are idempotent; invalid states/amounts raise."""
    first_release = data.draw(st.integers(min_value=1, max_value=principal_cents))
    _assert_duplicate_idempotent_across_states(principal_cents, first_release)
    _assert_invalid_state_and_amount_errors(principal_cents)
