from types import MappingProxyType
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[MappingProxyType[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Compute tier fee and weighted pro-rata cent shares with exact conservation."""
    if gross_cents < 0:
        raise ValueError(f"gross_cents must be non-negative, got {gross_cents}")
    if not weights:
        raise ValueError("weights must be non-empty")
    for idx, weight in enumerate(weights):
        if weight <= 0:
            raise ValueError(
                f"all weights must be strictly positive, got {weight} at index {idx}"
            )
    tier_bps = TIER_BPS.get(tier)
    if tier_bps is None:
        raise ValueError(f"unsupported fee tier: {tier!r}")

    fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = [(net_cents * weight) // total_weight for weight in weights]
    rem = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if idx < rem else 0)
        for idx, base in enumerate(base_shares)
    )
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
