"""Data contracts for five-tier basis-point fee deduction and pro-rata splits."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt

type SharesTuple = Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]
type WeightsTuple = Annotated[tuple[PositiveInt, ...], Field(min_length=1, max_length=65_536)]


class FeeTier(StrEnum):
    """Five-tier fee schedule expressed by tier identifier."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


class SplitAllocation(BaseModel):
    """Exact integer-cent fee deduction and pro-rata share breakdown."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: SharesTuple
