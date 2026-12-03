"""Basis-point fee deduction and exact pro-rata integer-cent split."""

import icontract
from jezz.guards import NonNegativeInt, jezz_callable

from bps_split.contracts import (
    FEE_TIER_BPS,
    FeeTier,
    SplitAllocation,
    WeightsTuple,
)


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(w > 0 for w in weights))
@icontract.ensure(
    lambda result, gross_cents, weights: (
        result.fee_cents + sum(result.shares_cents) == gross_cents
        and len(result.shares_cents) == len(weights)
    )
)
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightsTuple,
) -> SplitAllocation:
    """Deduct a tier basis-point fee and split net cents pro-rata by weights."""
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // 10_000
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    if total_weight <= 0:
        raise ValueError("weights must sum to a positive integer")
    base_shares = tuple((net_cents * weight) // total_weight for weight in weights)
    remainder = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if index < remainder else 0)
        for index, base in enumerate(base_shares)
    )
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
