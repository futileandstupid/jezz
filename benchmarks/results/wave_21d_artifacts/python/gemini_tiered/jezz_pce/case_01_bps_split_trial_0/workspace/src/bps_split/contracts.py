"""Data contracts for five-tier basis-point fee deduction and pro-rata cent splits."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Self

from pydantic import BaseModel, Field, model_validator

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt

type BasisPoints = Annotated[int, Field(ge=0, le=10_000)]
type ShareCentsTuple = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]
type WeightTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]


class FeeTier(StrEnum):
    """Fee tier determining basis-point fee deduction."""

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
    }
)


class SplitAllocation(BaseModel):
    """Exact integer-cent fee deduction and pro-rata share allocation result."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: ShareCentsTuple

    @model_validator(mode="after")
    def _validate_net_conservation(self) -> Self:
        """Ensure allocated shares sum exactly to net_cents."""
        total_shares = sum(self.shares_cents)
        if total_shares != self.net_cents:
            msg = (
                f"Allocated shares sum ({total_shares}) must equal "
                f"net_cents ({self.net_cents})."
            )
            raise ValueError(msg)
        return self
