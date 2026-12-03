"""Pure deterministic FSM transitions for escrow ledgers."""

from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a positive exact-int principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int):
        raise ValueError("principal_cents must be a strict int")
    if principal_cents < 1:
        raise ValueError(f"principal_cents must be >= 1, got {principal_cents}")
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_state_toggle(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    target_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN without altering cent balances."""
    if event.amount_cents != 0:
        raise ValueError(
            f"{event.action.value.upper()} event requires amount_cents == 0, "
            f"got {event.amount_cents}"
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=target_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_disbursement(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    """Move held cents into released or refunded cents and close when held reaches zero."""
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.value.upper()} amount_cents ({event.amount_cents}) must be "
            f"between 1 and held_cents ({ledger.held_cents})"
        )
    new_held = ledger.held_cents - event.amount_cents
    new_released = (
        ledger.released_cents + event.amount_cents
        if is_release
        else ledger.released_cents
    )
    new_refunded = (
        ledger.refunded_cents
        if is_release
        else ledger.refunded_cents + event.amount_cents
    )
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_state_toggle(ledger, event, target_state=EscrowState.FROZEN)


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_state_toggle(ledger, event, target_state=EscrowState.FUNDED)


def _apply_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_disbursement(ledger, event, is_release=True)


def _apply_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    return _apply_disbursement(ledger, event, is_release=False)


_TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.RELEASE): _apply_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _apply_refund,
    (EscrowState.FUNDED, ActionKind.FREEZE): _apply_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _apply_unfreeze,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an EscrowEvent idempotently to an EscrowLedger via table dispatch."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    handler = _TRANSITION_TABLE.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Action '{event.action}' is not permitted in state '{ledger.state}'"
        )
    return handler(ledger, event)
