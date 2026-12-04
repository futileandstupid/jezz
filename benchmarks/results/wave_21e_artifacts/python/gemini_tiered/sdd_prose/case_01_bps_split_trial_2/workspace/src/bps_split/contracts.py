from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported payout fee tiers."""

    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    """Immutable result of a tiered fee and pro-rata payout allocation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
