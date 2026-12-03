"""Data contracts for basis-point fee deduction and pro-rata cent splitting."""

from enum import StrEnum
from typing import Annotated

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt
from pydantic import BaseModel, Field


class FeeTier(StrEnum):
    """Fee tier schedule for basis-point fee deduction."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


class SplitAllocation(BaseModel):
    """Exact integer-cent fee deduction and pro-rata share allocation."""

    model_config = STRICT_FROZEN_CONFIG

    fee_cents: NonNegativeInt
    net_cents: NonNegativeInt
    shares_cents: Annotated[tuple[NonNegativeInt, ...], Field(min_length=1, max_length=65_536)]
