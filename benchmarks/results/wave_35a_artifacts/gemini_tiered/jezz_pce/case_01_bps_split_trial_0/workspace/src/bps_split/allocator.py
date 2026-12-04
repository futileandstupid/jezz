"""Pro-rata integer-cent payout allocator with five-tier basis-point fees."""

from __future__ import annotations

import icontract
from jezz.guards import NonNegativeInt, jezz_callable

from bps_split.contracts import (
    BPS_DENOMINATOR,
    FEE_TIER_BPS,
    FeeTier,
    SplitAllocation,
    WeightsTuple,
)


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(weight > 0 for weight in weights))
@icontract.ensure(
    lambda gross_cents, weights, result: (
        result.fee_cents + sum(result.shares_cents) == gross_cents
        and len(result.shares_cents) == len(weights)
    ),
)
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightsTuple,
) -> SplitAllocation:
    """Deduct a tier basis-point fee and split net cents pro-rata by integer weights."""
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    if total_weight <= 0:
        msg = f"sum(weights) must be positive, got {total_weight}"
        raise ValueError(msg)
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
