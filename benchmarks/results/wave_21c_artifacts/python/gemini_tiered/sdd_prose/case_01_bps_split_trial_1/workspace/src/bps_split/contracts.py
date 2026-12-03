from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported basis-point fee tiers."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


class SplitAllocation(BaseModel):
    """Validated exact-cent fee and pro-rata share allocation result."""

    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
