"""Data contracts for five-tier basis-point fee deduction and pro-rata split allocation."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Self

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt
from pydantic import BaseModel, Field, model_validator

type BasisPoints = Annotated[int, Field(ge=0, le=10_000)]
type SharesTuple = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]
type WeightsTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]


class FeeTier(StrEnum):
    """Fee tier schedule for basis-point fee deduction."""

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
    },
)


class SplitAllocation(BaseModel):
    """Exact integer-cent result of fee deduction and pro-rata payout allocation."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: SharesTuple

    @model_validator(mode="after")
    def _validate_net_conservation(self) -> Self:
        total_shares = sum(self.shares_cents)
        if total_shares != self.net_cents:
            msg = f"sum(shares_cents) ({total_shares}) must equal net_cents ({self.net_cents})"
            raise ValueError(msg)
        return self
