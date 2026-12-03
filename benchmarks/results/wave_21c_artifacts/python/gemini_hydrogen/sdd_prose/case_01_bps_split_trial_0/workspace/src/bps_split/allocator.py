"""Exact-integer fee deduction and pro-rata payout allocation."""

from types import MappingProxyType

from bps_split.contracts import FeeTier, SplitAllocation

BASIS_POINTS_DENOMINATOR: int = 10_000

FEE_TIER_BPS: MappingProxyType[FeeTier, int] = MappingProxyType(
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
    """Deduct a basis-point tier fee and split net cents pro-rata by weights."""
    tier_bps = FEE_TIER_BPS.get(tier)
    if tier_bps is None:
        raise ValueError(f"Unsupported fee tier: {tier!r}")
    if gross_cents < 0:
        raise ValueError(f"gross_cents must be non-negative, got {gross_cents}")
    if not weights:
        raise ValueError("weights must not be empty")
    if any(w <= 0 for w in weights):
        raise ValueError("all weights must be positive integers")

    fee_cents = (gross_cents * tier_bps) // BASIS_POINTS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = [(net_cents * w) // total_weight for w in weights]
    remainder = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if idx < remainder else 0)
        for idx, base in enumerate(base_shares)
    )

    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
