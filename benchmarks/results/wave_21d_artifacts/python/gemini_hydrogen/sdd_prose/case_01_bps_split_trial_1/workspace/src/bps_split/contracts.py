from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported fee tiers mapped to basis-point rates."""

    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    """Structured result of a fee deduction and pro-rata split."""

    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
