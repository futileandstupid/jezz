"""Pure state transitions for the escrow finite state machine."""

from collections.abc import Callable, Mapping

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
        raise ValueError(
            f'principal_cents must be an integer >= 1, got {principal_cents!r}'
        )
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
        applied_event_ids=(),
    )


def _apply_lock_transition(
    ledger: EscrowLedger,
    event: EscrowEvent,
    target_state: EscrowState,
) -> EscrowLedger:
    """Transition between FUNDED and FROZEN without altering monetary balances."""
    if event.amount_cents != 0:
        raise ValueError(
            f'{event.action.value} event must have amount_cents == 0, '
            f'got {event.amount_cents}'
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
    """Disburse funds via release or refund and close the ledger if held_cents hits zero."""
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        raise ValueError(
            f'{event.action.value} amount_cents must be in [1, {ledger.held_cents}], '
            f'got {event.amount_cents}'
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


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Freeze a funded escrow ledger."""
    return _apply_lock_transition(ledger, event, EscrowState.FROZEN)


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Unfreeze a frozen escrow ledger."""
    return _apply_lock_transition(ledger, event, EscrowState.FUNDED)


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Release held funds from a funded escrow ledger."""
    return _apply_disbursement(ledger, event, is_release=True)


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Refund held funds from a funded escrow ledger."""
    return _apply_disbursement(ledger, event, is_release=False)


_TRANSITION_HANDLERS: Mapping[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
}


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an escrow event idempotently using the (state, action) transition table."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    handler = _TRANSITION_HANDLERS.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f'Disallowed transition: state={ledger.state.value!r}, '
            f'action={event.action.value!r}'
        )
    return handler(ledger, event)
