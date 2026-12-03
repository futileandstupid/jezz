from bps_split.contracts import FeeTier, SplitAllocation

BASIS_POINTS_DENOMINATOR: int = 10_000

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
    """Deduct a tier basis-point fee and allocate net cents pro-rata by weights."""
    if gross_cents < 0:
        raise ValueError("gross_cents must be non-negative")
    if not isinstance(tier, FeeTier) or tier not in TIER_BPS:
        raise ValueError(f"Unsupported fee tier: {tier!r}")
    if len(weights) == 0:
        raise ValueError("weights must not be empty")
    if any(w <= 0 for w in weights):
        raise ValueError("All weights must be strictly positive integers")

    tier_bps = TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // BASIS_POINTS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = [(net_cents * weight) // total_weight for weight in weights]
    rem = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if index < rem else 0)
        for index, base in enumerate(base_shares)
    )

    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
