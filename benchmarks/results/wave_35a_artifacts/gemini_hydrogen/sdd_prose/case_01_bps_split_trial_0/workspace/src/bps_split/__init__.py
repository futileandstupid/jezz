"""Public API for the bps_split package."""

from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = ["FeeTier", "SplitAllocation", "allocate_payout"]
