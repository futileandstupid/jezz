import icontract
from jezz.guards import PositiveInt, jezz_callable

from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow


@icontract.require(lambda principal_cents: principal_cents >= 1)
@icontract.ensure(
    lambda result, principal_cents: (
        result.principal_cents == principal_cents
        and result.held_cents + result.released_cents + result.refunded_cents == principal_cents
    )
)
@jezz_callable
def replay_escrow_batch(
    principal_cents: PositiveInt,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    """Open an escrow ledger and replay an ordered batch of events idempotently."""
    ledger = open_escrow(principal_cents)
    for event in events:
        ledger = apply_escrow_event(ledger, event)
    return ledger
