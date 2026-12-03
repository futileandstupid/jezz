"""Pro-rata integer-cent payout allocator with five-tier basis-point fee deduction."""

from typing import Annotated

import icontract
from pydantic import Field

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import NonNegativeInt, PositiveInt, jezz_callable

type PositiveWeights = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(w > 0 for w in weights))
@icontract.ensure(lambda result, gross_cents: result.fee_cents + sum(result.shares_cents) == gross_cents)
@icontract.ensure(lambda result: result.net_cents == sum(result.shares_cents))
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: PositiveWeights,
) -> SplitAllocation:
    """Deduct tier basis-point fee and allocate net cents pro-rata by positive integer weights."""
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // 10_000
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    base_shares = tuple((net_cents * weight) // total_weight for weight in weights)
    rem = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
