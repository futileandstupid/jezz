from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType({
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
})


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Deduct a tier-based bps fee and distribute net cents pro-rata by integer weights."""
    if isinstance(gross_cents, bool) or not isinstance(gross_cents, int) or gross_cents < 0:
        raise ValueError(f"gross_cents must be a non-negative integer, got {gross_cents!r}")

    tier_bps = TIER_BPS.get(tier)
    if tier_bps is None:
        raise ValueError(f"Unsupported fee tier: {tier!r}")

    if not weights:
        raise ValueError("weights must not be empty")

    for idx, weight in enumerate(weights):
        if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
            raise ValueError(
                f"All weights must be positive integers, got {weight!r} at index {idx}"
            )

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
