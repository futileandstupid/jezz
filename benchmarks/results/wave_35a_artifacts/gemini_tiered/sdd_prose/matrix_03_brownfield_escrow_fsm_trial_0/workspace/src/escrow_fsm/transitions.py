"""Pure constructors and lookup-table state transitions for the escrow FSM."""

from collections.abc import Callable, Mapping
from types import MappingProxyType

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

TransitionKey = tuple[EscrowState, ActionKind]
TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Open a new FUNDED escrow ledger with a strictly positive integer principal."""
    if isinstance(principal_cents, bool) or not isinstance(principal_cents, int):
        raise ValueError(
            f"principal_cents must be an exact integer, got {type(principal_cents).__name__}: {principal_cents!r}"
        )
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


def _handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FUNDED ledger to FROZEN on a zero-amount FREEZE event."""
    if event.amount_cents != 0:
        raise ValueError(
            f"FREEZE event must have amount_cents == 0, got {event.amount_cents}"
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FROZEN,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Transition a FROZEN ledger to FUNDED on a zero-amount UNFREEZE event."""
    if event.amount_cents != 0:
        raise ValueError(
            f"UNFREEZE event must have amount_cents == 0, got {event.amount_cents}"
        )
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=ledger.held_cents,
        released_cents=ledger.released_cents,
        refunded_cents=ledger.refunded_cents,
        state=EscrowState.FUNDED,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _validate_disbursement_amount(ledger: EscrowLedger, event: EscrowEvent) -> None:
    """Validate that a disbursement event amount is between 1 and ledger.held_cents."""
    if event.amount_cents < 1:
        raise ValueError(
            f"{event.action.value.upper()} event must have amount_cents >= 1, got {event.amount_cents}"
        )
    if event.amount_cents > ledger.held_cents:
        raise ValueError(
            f"{event.action.value.upper()} amount_cents ({event.amount_cents}) "
            f"exceeds held_cents ({ledger.held_cents})"
        )


def _handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Disburse held funds to released_cents, closing the ledger if held_cents reaches 0."""
    _validate_disbursement_amount(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_released = ledger.released_cents + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=new_released,
        refunded_cents=ledger.refunded_cents,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


def _handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Disburse held funds to refunded_cents, closing the ledger if held_cents reaches 0."""
    _validate_disbursement_amount(ledger, event)
    new_held = ledger.held_cents - event.amount_cents
    new_refunded = ledger.refunded_cents + event.amount_cents
    new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    return EscrowLedger(
        principal_cents=ledger.principal_cents,
        held_cents=new_held,
        released_cents=ledger.released_cents,
        refunded_cents=new_refunded,
        state=new_state,
        applied_event_ids=(*ledger.applied_event_ids, event.event_id),
    )


_TRANSITION_TABLE: Mapping[TransitionKey, TransitionHandler] = MappingProxyType(
    {
        (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
        (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
        (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
        (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
    }
)


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply an event idempotently to an escrow ledger via table-driven dispatch."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    handler = _TRANSITION_TABLE.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Invalid transition: action {event.action!r} is not allowed in state {ledger.state!r}"
        )
    return handler(ledger, event)
