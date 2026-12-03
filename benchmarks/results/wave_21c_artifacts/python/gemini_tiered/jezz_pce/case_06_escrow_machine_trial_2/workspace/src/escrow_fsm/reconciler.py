"""Batch reconciliation and replay for escrow milestone events."""

import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import EscrowEventBatch, EscrowLedger, EscrowState
from escrow_fsm.transitions import apply_escrow_event, open_escrow


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents
        == principal_cents
        and (result.state == EscrowState.CLOSED) == (result.held_cents == 0)
    )
)
@jezz_callable
def replay_escrow_batch(
    principal_cents: PositiveInt,
    events: EscrowEventBatch,
) -> EscrowLedger:
    """Open an escrow ledger and replay a batch of events in order."""
    ledger = open_escrow(principal_cents)
    for event in events:
        ledger = apply_escrow_event(ledger, event)
    return ledger
