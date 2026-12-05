"""Exact basis-point fee deduction and pro-rata integer-cent allocator."""

from types import MappingProxyType
from typing import Annotated, Final

import icontract
from jezz.guards import NonNegativeInt, PositiveInt, jezz_callable
from pydantic import Field

from bps_split.contracts import FeeTier, SplitAllocation

_BPS_DENOMINATOR: Final[PositiveInt] = 10_000

_TIER_BPS: Final[MappingProxyType[FeeTier, NonNegativeInt]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


@icontract.require(lambda gross_cents: gross_cents >= 0)
@icontract.require(lambda weights: len(weights) >= 1 and all(w > 0 for w in weights))
@icontract.ensure(
    lambda gross_cents, result: result.fee_cents + sum(result.shares_cents) == gross_cents
)
@icontract.ensure(
    lambda gross_cents, result: result.fee_cents + result.net_cents == gross_cents
)
@icontract.ensure(lambda weights, result: len(result.shares_cents) == len(weights))
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)],
) -> SplitAllocation:
    """Deduct basis-point fee and split net cents pro-rata with deterministic remainder."""
    tier_bps = _TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    total_weight = sum(weights)
    base_shares = tuple((net_cents * weight) // total_weight for weight in weights)
    remainder = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if idx < remainder else 0) for idx, base in enumerate(base_shares)
    )
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
