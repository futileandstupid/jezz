"""Batch replay reconciler for the escrow milestone state machine."""

from typing import Annotated

import icontract
from jezz.guards import PositiveInt, jezz_callable
from pydantic import Field

from escrow_fsm import transitions
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

type EscrowEventBatch = Annotated[tuple[EscrowEvent, ...], Field(max_length=10_000)]


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda principal_cents, result: (
        result.principal_cents == principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents == principal_cents
    )
)
@jezz_callable
def replay_escrow_batch(
    principal_cents: PositiveInt,
    events: EscrowEventBatch,
) -> EscrowLedger:
    """Replay an ordered batch of escrow events from a freshly opened ledger."""
    ledger = transitions.open_escrow(principal_cents)
    for event in events:
        ledger = transitions.apply_escrow_event(ledger, event)
    return ledger
