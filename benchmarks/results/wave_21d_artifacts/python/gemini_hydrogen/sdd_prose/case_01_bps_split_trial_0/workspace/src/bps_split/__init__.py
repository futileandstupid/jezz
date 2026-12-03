"""Deterministic exact-integer basis-point fee deduction and pro-rata payout splitting."""

from bps_split.allocator import allocate_payout
from bps_split.contracts import TIER_BPS, FeeTier, SplitAllocation

__all__ = [
    "TIER_BPS",
    "FeeTier",
    "SplitAllocation",
    "allocate_payout",
]
