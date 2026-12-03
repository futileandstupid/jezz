"""Data contracts for five-tier basis-point fee deduction and pro-rata cent splitting."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt

type FeeBps = Annotated[int, Field(ge=0, le=10_000)]
type WeightTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]
type ShareTuple = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]


class FeeTier(StrEnum):
    """Supported fee tiers for basis-point deduction."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


FEE_TIER_BPS: Final[MappingProxyType[FeeTier, FeeBps]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


class SplitAllocation(BaseModel):
    """Exact integer-cent payout allocation after basis-point fee deduction."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: ShareTuple
