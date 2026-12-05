"""Data contracts for five-tier basis-point fee deduction and payout splitting."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt
from pydantic import BaseModel, Field

type BasisPoints = Annotated[int, Field(ge=0, le=10_000)]
type WeightTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]
type ShareTuple = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]


class FeeTier(StrEnum):
    """Five-tier basis-point fee schedule identifiers."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


FEE_TIER_BPS: Final[MappingProxyType[FeeTier, BasisPoints]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


class SplitAllocation(BaseModel):
    """Exact integer-cent fee deduction and pro-rata share allocation result."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: ShareTuple
