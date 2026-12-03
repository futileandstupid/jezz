"""Deterministic batch reconciliation for escrow finite-state machine events."""

from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    """Initialize an escrow ledger and sequentially apply all events in the batch."""
    ledger = open_escrow(principal_cents)
    for event in events:
        ledger = apply_escrow_event(ledger, event)
    return ledger
