"""Exact basis-point fee deduction and pro-rata integer-cent split allocator."""

from typing import Final

import icontract

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation, WeightTuple
from jezz.guards import NonNegativeInt, PositiveInt, jezz_callable

_BPS_DENOMINATOR: Final[PositiveInt] = 10_000


@icontract.require(lambda gross_cents: gross_cents >= 0, "gross_cents must be non-negative")
@icontract.require(
    lambda weights: len(weights) >= 1 and all(w > 0 for w in weights),
    "weights must be non-empty with strictly positive integer weights",
)
@icontract.ensure(
    lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents,
    "fee_cents plus shares_cents must conserve gross_cents",
)
@icontract.ensure(
    lambda weights, result: len(result.shares_cents) == len(weights),
    "shares_cents length must match weights length",
)
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightTuple,
) -> SplitAllocation:
    """Deduct a tier-based basis-point fee and split net cents pro-rata by weights."""
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    if total_weight <= 0:
        raise ValueError("Total weight must be strictly positive")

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
