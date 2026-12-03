"""Domain contracts and basis-point fee tier definitions for bps_split."""

from enum import StrEnum
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported fee tiers with corresponding basis-point rates."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


TIER_BPS: MappingProxyType[FeeTier, int] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


class SplitAllocation(BaseModel):
    """Immutable record of fee deduction and pro-rata recipient cent shares."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
