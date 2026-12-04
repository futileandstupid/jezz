"""Exact integer-cent fee deduction and pro-rata payout allocation."""

import icontract
from jezz.guards import NonNegativeInt, jezz_callable

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation, WeightTuple


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(weight > 0 for weight in weights))
@icontract.ensure(lambda gross_cents, result: result.fee_cents + result.net_cents == gross_cents)
@icontract.ensure(lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents)
@icontract.ensure(lambda weights, result: len(result.shares_cents) == len(weights))
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightTuple,
) -> SplitAllocation:
    """Deduct basis-point fee and allocate net cents pro-rata with deterministic prefix remainder."""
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


__all__ = ["allocate_payout"]
