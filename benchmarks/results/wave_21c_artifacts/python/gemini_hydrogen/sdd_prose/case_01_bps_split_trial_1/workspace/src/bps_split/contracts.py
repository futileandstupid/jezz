from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported platform fee tiers in basis points."""

    RETAIL = "retail"       # 35 bps
    PLUS = "plus"           # 20 bps
    PRIME = "prime"         # 10 bps
    SOVEREIGN = "sovereign" # 3 bps
    INTERNAL = "internal"   # 0 bps


class SplitAllocation(BaseModel):
    """Result of a deterministic basis-point fee and pro-rata payout split."""

    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
