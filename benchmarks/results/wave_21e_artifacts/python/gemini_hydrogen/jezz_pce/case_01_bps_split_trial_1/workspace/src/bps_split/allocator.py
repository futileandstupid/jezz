"""Five-tier basis-point fee deduction and exact pro-rata integer-cent allocator."""

from typing import Annotated

import icontract
from pydantic import Field

from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import NonNegativeInt, PositiveInt, jezz_callable

type WeightsTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]


@icontract.require(lambda gross_cents: gross_cents >= 0, "gross_cents must be non-negative")
@icontract.require(lambda weights: len(weights) >= 1, "weights must be non-empty")
@icontract.require(lambda weights: all(weight > 0 for weight in weights), "all weights must be positive")
@icontract.ensure(
    lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents,
    "fee_cents + sum(shares_cents) must equal gross_cents",
)
@icontract.ensure(
    lambda weights, result: len(result.shares_cents) == len(weights),
    "shares_cents length must match weights length",
)
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: WeightsTuple,
) -> SplitAllocation:
    """Deduct tier basis-point fee and split net cents pro-rata with deterministic remainder."""
    if gross_cents < 0:
        raise ValueError(f"gross_cents must be non-negative, got {gross_cents}")
    if not weights:
        raise ValueError("weights must be non-empty")
    if any(weight <= 0 for weight in weights):
        raise ValueError("all weights must be positive")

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
