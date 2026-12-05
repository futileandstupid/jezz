"""Data contracts for five-tier basis-point fee deduction and pro-rata cent splitting."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt

type BpsRate = Annotated[int, Field(ge=0, le=10_000)]
type SharesCents = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]
type WeightsTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]


class FeeTier(StrEnum):
    """Five-tier basis-point fee schedule."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


FEE_TIER_BPS: Final[MappingProxyType[FeeTier, BpsRate]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


class SplitAllocation(BaseModel):
    """Exact integer-cent fee deduction and pro-rata split allocation."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: SharesCents
