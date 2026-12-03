from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


def _resolve_tier_bps(tier: FeeTier) -> int:
    """Resolve a FeeTier to its basis-point rate or raise ValueError."""
    tier_bps = TIER_BPS.get(tier)
    if tier_bps is None:
        raise ValueError(f"Unsupported fee tier: {tier!r}")
    return tier_bps


def _validate_inputs(gross_cents: int, weights: tuple[int, ...]) -> None:
    """Validate gross_cents and recipient weights before allocation."""
    if isinstance(gross_cents, bool) or gross_cents < 0:
        raise ValueError("gross_cents must be a non-negative integer")
    if len(weights) == 0:
        raise ValueError("weights must contain at least one positive integer")
    if any(isinstance(weight, bool) or weight <= 0 for weight in weights):
        raise ValueError("All weights must be positive integers")


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Allocate gross_cents into fee_cents and pro-rata shares_cents using exact integer math."""
    _validate_inputs(gross_cents, weights)
    tier_bps: int = _resolve_tier_bps(tier)

    fee_cents: int = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents: int = gross_cents - fee_cents

    total_weight: int = sum(weights)
    base_shares: tuple[int, ...] = tuple(
        (net_cents * weight) // total_weight for weight in weights
    )
    remainder: int = net_cents - sum(base_shares)
    shares_cents: tuple[int, ...] = tuple(
        base + (1 if index < remainder else 0)
        for index, base in enumerate(base_shares)
    )

    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
