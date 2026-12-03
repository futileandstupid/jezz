"""Basis-point fee deduction and exact pro-rata integer-cent split allocator."""

from typing import Final

import icontract
from jezz.guards import NonNegativeInt, jezz_callable

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation, WeightsTuple

_BPS_DENOMINATOR: Final[int] = 10_000


@icontract.require(lambda gross_cents: gross_cents >= 0, "gross_cents must be non-negative")
@icontract.require(lambda weights: len(weights) >= 1, "weights must be non-empty")
@icontract.require(lambda weights: all(weight > 0 for weight in weights), "all weights must be positive")
@icontract.ensure(
    lambda gross_cents, result: result.fee_cents + result.net_cents == gross_cents,
    "fee_cents + net_cents must equal gross_cents",
)
@icontract.ensure(
    lambda weights, result: len(result.shares_cents) == len(weights),
    "shares_cents length must match weights length",
)
@icontract.ensure(
    lambda result: sum(result.shares_cents) == result.net_cents,
    "sum of shares_cents must equal net_cents",
)
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightsTuple,
) -> SplitAllocation:
    """Deduct the tier basis-point fee and split net_cents pro-rata across weights."""
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    base_shares = tuple((net_cents * weight) // total_weight for weight in weights)
    remainder = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if idx < remainder else 0)
        for idx, base in enumerate(base_shares)
    )
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
