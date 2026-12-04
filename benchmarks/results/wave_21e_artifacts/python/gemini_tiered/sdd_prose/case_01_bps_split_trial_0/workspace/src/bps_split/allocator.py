"""Exact integer payout fee and pro-rata allocation engine."""

from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: dict[FeeTier, int] = {
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
}


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Compute exact integer fee and weighted pro-rata shares for a gross payout."""
    if gross_cents < 0:
        raise ValueError(f"gross_cents must be non-negative, got {gross_cents}")

    tier_bps = TIER_BPS.get(tier)
    if tier_bps is None:
        raise ValueError(f"Unsupported fee tier: {tier!r}")

    if not weights:
        raise ValueError("weights must not be empty")

    for index, weight in enumerate(weights):
        if weight <= 0:
            raise ValueError(
                f"All weights must be positive integers, got invalid weight {weight} at index {index}"
            )

    fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = [(net_cents * weight) // total_weight for weight in weights]
    remainder = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if index < remainder else 0)
        for index, base in enumerate(base_shares)
    )

    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
