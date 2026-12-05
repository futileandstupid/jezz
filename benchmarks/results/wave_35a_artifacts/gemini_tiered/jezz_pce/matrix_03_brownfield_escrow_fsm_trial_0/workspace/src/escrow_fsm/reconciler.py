"""Batch reconciliation and replay for escrow milestone events."""

from typing import Annotated

import icontract
from pydantic import Field

from escrow_fsm import transitions as _transitions
from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from jezz.guards import PositiveInt, jezz_callable

type EscrowEventBatch = Annotated[tuple[EscrowEvent, ...], Field(max_length=10_000)]


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents
        == principal_cents
    )
)
@jezz_callable
def replay_escrow_batch(
    principal_cents: PositiveInt,
    events: EscrowEventBatch,
) -> EscrowLedger:
    """Replay a sequence of escrow events from an initial principal."""
    ledger: EscrowLedger = _transitions.open_escrow(principal_cents)
    for event in events:
        ledger = _transitions.apply_escrow_event(ledger, event)
    return ledger
