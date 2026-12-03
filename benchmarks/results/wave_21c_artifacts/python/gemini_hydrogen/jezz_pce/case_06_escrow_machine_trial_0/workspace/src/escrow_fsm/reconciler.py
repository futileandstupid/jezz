"""Batch replay and reconciliation for the escrow milestone state machine."""

from typing import Annotated

import icontract
from jezz.guards import PositiveInt, jezz_callable
from pydantic import Field

from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow

type EventBatch = Annotated[tuple[EscrowEvent, ...], Field(max_length=10_000)]


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda principal_cents, result: (
        result.principal_cents == principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents
        == principal_cents
    )
)
@jezz_callable
def replay_escrow_batch(
    principal_cents: PositiveInt,
    events: EventBatch,
) -> EscrowLedger:
    """Open an escrow ledger and replay an ordered batch of events."""
    ledger = open_escrow(principal_cents)
    for event in events:
        ledger = apply_escrow_event(ledger, event)
    return ledger
