"""Pro-rata integer-cent payout allocation with five-tier basis-point fees."""

import icontract

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation, WeightTuple
from jezz.guards import NonNegativeInt, jezz_callable


@icontract.require(
    lambda gross_cents: gross_cents >= 0,
    "gross_cents must be non-negative",
)
@icontract.require(
    lambda weights: len(weights) >= 1 and all(weight > 0 for weight in weights),
    "weights must be a non-empty tuple of positive integers",
)
@icontract.ensure(
    lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents,
    "fee_cents plus sum of shares_cents must equal gross_cents",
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
    """Deduct tier basis-point fee and split net cents pro-rata across weights."""
    if tier not in FEE_TIER_BPS:
        raise ValueError(f"Unsupported fee tier: {tier!r}")
    total_weight = sum(weights)
    if total_weight <= 0:
        raise ValueError(f"Total weight must be positive, got {total_weight}")

    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // 10_000
    net_cents = gross_cents - fee_cents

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
