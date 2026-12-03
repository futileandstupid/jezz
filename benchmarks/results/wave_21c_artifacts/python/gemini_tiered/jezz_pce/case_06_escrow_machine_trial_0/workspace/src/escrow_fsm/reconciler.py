"""Batch event replay reconciler for the escrow milestone finite state machine."""

from typing import Annotated

import icontract
from pydantic import Field

from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow
from jezz.guards import PositiveInt, jezz_callable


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
    events: Annotated[tuple[EscrowEvent, ...], Field(max_length=65_536)],
) -> EscrowLedger:
    """Replay an ordered batch of escrow events starting from an opened ledger."""
    ledger = open_escrow(principal_cents)
    for event in events:
        ledger = apply_escrow_event(ledger, event)
    return ledger
