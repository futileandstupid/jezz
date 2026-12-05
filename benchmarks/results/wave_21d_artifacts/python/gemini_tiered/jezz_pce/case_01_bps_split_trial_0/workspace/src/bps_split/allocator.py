"""Five-tier basis-point fee deduction and exact pro-rata integer-cent split allocator."""

import icontract

from bps_split.contracts import (
    FEE_TIER_BPS,
    FeeTier,
    SplitAllocation,
    WeightTuple,
)
from jezz.guards import NonNegativeInt, jezz_callable

_BPS_DENOMINATOR = 10_000


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(w > 0 for w in weights))
@icontract.ensure(lambda gross_cents, result: result.fee_cents + result.net_cents == gross_cents)
@icontract.ensure(lambda result, weights: len(result.shares_cents) == len(weights))
@icontract.ensure(lambda result: sum(result.shares_cents) == result.net_cents)
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightTuple,
) -> SplitAllocation:
    """Deduct tier basis-point fee and split net cents pro-rata with prefix remainder."""
    total_weight = sum(weights)
    if total_weight <= 0:
        msg = f"Total weight ({total_weight}) must be positive."
        raise ValueError(msg)
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    base_shares = tuple((net_cents * w) // total_weight for w in weights)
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
