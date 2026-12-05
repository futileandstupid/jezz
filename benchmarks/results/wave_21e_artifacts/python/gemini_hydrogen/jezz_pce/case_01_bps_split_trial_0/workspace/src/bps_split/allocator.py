"""Pro-rata integer-cent payout allocator with basis-point fee deduction."""

from typing import Final

import icontract

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation, WeightsTuple
from jezz.guards import NonNegativeInt, jezz_callable

_BPS_DENOMINATOR: Final[int] = 10_000


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(weight >= 1 for weight in weights))
@icontract.ensure(lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents)
@icontract.ensure(lambda weights, result: len(result.shares_cents) == len(weights))
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightsTuple,
) -> SplitAllocation:
    """Deduct the tier basis-point fee and allocate net cents pro-rata by positive weights."""
    fee_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * fee_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    base_shares = tuple((net_cents * weight) // total_weight for weight in weights)
    remainder = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if idx < remainder else 0) for idx, base in enumerate(base_shares)
    )
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
