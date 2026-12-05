"""Basis-point fee deduction and pro-rata integer-cent payout allocator."""

from typing import Final

import icontract

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation, WeightTuple
from jezz.guards import NonNegativeInt, jezz_callable

_BPS_DENOMINATOR: Final[int] = 10_000


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(w > 0 for w in weights))
@icontract.ensure(lambda result, gross_cents: result.fee_cents + result.net_cents == gross_cents)
@icontract.ensure(
    lambda result, gross_cents: result.fee_cents + sum(result.shares_cents) == gross_cents
)
@icontract.ensure(lambda result, weights: len(result.shares_cents) == len(weights))
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightTuple,
) -> SplitAllocation:
    """Deduct tier basis-point fee and split net cents pro-rata with deterministic remainder."""
    tier_bps = FEE_TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    if total_weight <= 0:
        raise ValueError("total_weight must be positive")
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
