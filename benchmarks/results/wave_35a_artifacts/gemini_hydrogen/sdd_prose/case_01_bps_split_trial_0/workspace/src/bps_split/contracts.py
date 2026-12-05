"""Domain contracts for payout fee tiers and split allocations."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported payout fee tiers expressed as string identifiers."""

    RETAIL = "retail"  # 35 bps
    PLUS = "plus"  # 20 bps
    PRIME = "prime"  # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"  # 0 bps


class SplitAllocation(BaseModel):
    """Exact-integer breakdown of a payout into fee, net, and recipient shares."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
