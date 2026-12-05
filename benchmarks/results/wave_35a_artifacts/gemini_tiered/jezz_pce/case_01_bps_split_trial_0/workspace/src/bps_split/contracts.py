"""Data contracts for basis-point fee deduction and pro-rata cent allocation."""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    NonNegativeInt,
    PositiveInt,
)
from pydantic import BaseModel, Field, model_validator

type RateBps = Annotated[int, Field(ge=0, le=10_000)]
type WeightsTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]
type SharesTuple = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]

BPS_DENOMINATOR: Final[int] = 10_000


class FeeTier(StrEnum):
    """Supported fee tiers with associated basis-point rates."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


FEE_TIER_BPS: Final[MappingProxyType[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    },
)


class SplitAllocation(BaseModel):
    """Result of applying a fee tier and pro-rata integer-cent split."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: SharesTuple

    @model_validator(mode="after")
    def _validate_net_conservation(self) -> SplitAllocation:
        """Ensure allocated cent shares sum exactly to net_cents."""
        total_shares = sum(self.shares_cents)
        if total_shares != self.net_cents:
            msg = f"sum(shares_cents) ({total_shares}) must equal net_cents ({self.net_cents})"
            raise ValueError(msg)
        return self
