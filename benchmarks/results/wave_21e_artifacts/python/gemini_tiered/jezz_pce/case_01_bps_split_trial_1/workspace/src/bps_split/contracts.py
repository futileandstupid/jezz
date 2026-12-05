"""Data contracts and domain types for basis-point fee deduction and pro-rata splits."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Self

from pydantic import BaseModel, Field, model_validator

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt

type BasisPoints = Annotated[int, Field(ge=0, le=10_000)]
type WeightTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]
type ShareTuple = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]


class FeeTier(StrEnum):
    """Supported fee tiers ordered from retail to internal."""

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
    """Exact integer-cent payout breakdown after basis-point fee deduction."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: ShareTuple

    @model_validator(mode="after")
    def _validate_net_conservation(self) -> Self:
        total_shares = sum(self.shares_cents)
        if total_shares != self.net_cents:
            raise ValueError(
                f"Sum of shares_cents ({total_shares}) must equal net_cents ({self.net_cents})"
            )
        return self
