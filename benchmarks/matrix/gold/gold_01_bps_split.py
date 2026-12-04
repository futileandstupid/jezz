"""Certified Gold Reference 01: Greenfield five-tier basis-point payout allocator."""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

import icontract
from pydantic import BaseModel, Field

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
)


class FeeTier(StrEnum):
    """Canonical settlement fee tier mapped to integer basis points."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


_TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)

type PositiveWeights = Annotated[
    tuple[PositiveInt, ...],
    WIRE_TUPLE_VALIDATOR,
    Field(min_length=1, max_length=1024),
]
type SharesTuple = Annotated[
    tuple[NonNegativeInt, ...],
    WIRE_TUPLE_VALIDATOR,
    Field(min_length=1, max_length=1024),
]


class SplitAllocation(BaseModel):
    """Exact integer-cent fee deduction and pro-rata share distribution."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: SharesTuple


@icontract.require(lambda gross_cents, fee_cents: fee_cents <= gross_cents)
@icontract.ensure(
    lambda gross_cents, fee_cents, result: (
        result + fee_cents == gross_cents and result <= gross_cents
    )
)
@jezz_callable
def compute_net_after_fee(
    gross_cents: NonNegativeInt,
    fee_cents: NonNegativeInt,
) -> NonNegativeInt:
    """Compute exact integer net cents conserving ``fee_cents + net_cents == gross_cents``."""
    return gross_cents - fee_cents


@icontract.ensure(
    lambda gross_cents, weights, result: (
        result.fee_cents + sum(result.shares_cents) == gross_cents
        and len(result.shares_cents) == len(weights)
    )
)
@jezz_callable
def allocate_payout(
    gross_cents: NonNegativeInt,
    tier: FeeTier,
    weights: PositiveWeights,
) -> SplitAllocation:
    """Deduct exact integer basis-point fee and allocate remainder cents deterministically."""
    bps = _TIER_BPS[tier]
    fee_cents = (gross_cents * bps) // 10_000
    net_cents = compute_net_after_fee(gross_cents, fee_cents)
    total_weight = sum(weights)
    base_shares = [(net_cents * w) // total_weight for w in weights]
    remainder = net_cents - sum(base_shares)
    shares = tuple(base + (1 if idx < remainder else 0) for idx, base in enumerate(base_shares))
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares,
    )
