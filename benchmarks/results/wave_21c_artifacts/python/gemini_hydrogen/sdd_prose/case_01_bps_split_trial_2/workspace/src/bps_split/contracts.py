from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict

BPS_DENOMINATOR: Final[int] = 10_000


class FeeTier(StrEnum):
    """Supported platform fee tiers in basis points."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


TIER_BPS: Final[dict[FeeTier, int]] = {
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
}


class SplitAllocation(BaseModel):
    """Immutable result of deducting a basis-point fee and splitting net cents pro-rata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
