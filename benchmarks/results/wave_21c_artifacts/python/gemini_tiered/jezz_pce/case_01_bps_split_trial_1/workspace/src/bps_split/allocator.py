"""Basis-point fee deduction and exact pro-rata integer-cent payout allocator."""

from __future__ import annotations

import icontract
from jezz.guards import NonNegativeInt, jezz_callable

from bps_split.contracts import (
    BPS_DENOMINATOR,
    FEE_TIER_BPS,
    FeeTier,
    SplitAllocation,
    WeightTuple,
)


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(w > 0 for w in weights))
@icontract.ensure(lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents)
@icontract.ensure(lambda weights, result: len(result.shares_cents) == len(weights))
@icontract.ensure(lambda result: result.net_cents == sum(result.shares_cents))
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightTuple,
) -> SplitAllocation:
    """Deduct tier basis-point fee and split net cents pro-rata with deterministic +1 remainder."""
    if tier not in FEE_TIER_BPS:
        msg = f"Unsupported fee tier: {tier!r}"
        raise ValueError(msg)

    total_weight = sum(weights)
    if total_weight <= 0:
        msg = f"Total weight must be positive, got {total_weight}"
        raise ValueError(msg)

    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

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
