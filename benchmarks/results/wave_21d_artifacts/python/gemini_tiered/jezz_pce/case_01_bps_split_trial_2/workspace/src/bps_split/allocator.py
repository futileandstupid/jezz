"""Exact basis-point fee deduction and pro-rata integer-cent split allocator."""

import icontract
from jezz.guards import NonNegativeInt, jezz_callable

from bps_split.contracts import (
    FEE_TIER_BPS,
    FeeTier,
    SplitAllocation,
    WeightsTuple,
)

_BPS_DENOMINATOR = 10_000


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(w > 0 for w in weights))
@icontract.ensure(
    lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents
)
@icontract.ensure(lambda weights, result: len(result.shares_cents) == len(weights))
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightsTuple,
) -> SplitAllocation:
    """Deduct basis-point fee and allocate net cents pro-rata with deterministic remainder."""
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    if total_weight <= 0:
        msg = f"sum(weights) must be positive, got {total_weight}"
        raise ValueError(msg)
    base_shares = [(net_cents * w) // total_weight for w in weights]
    rem = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
