"""Public package exports for bps_split."""

from bps_split.allocator import TIER_BPS, allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = [
    "FeeTier",
    "SplitAllocation",
    "TIER_BPS",
    "allocate_payout",
]
