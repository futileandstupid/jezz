"""Deterministic exact-integer fee deduction and pro-rata payout splitting."""

from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = [
    "FeeTier",
    "SplitAllocation",
    "allocate_payout",
]
