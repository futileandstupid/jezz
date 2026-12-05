"""Exact integer basis-point fee calculation and pro-rata payout allocator."""

from bps_split.contracts import FeeTier, SplitAllocation

_BPS_DENOMINATOR: int = 10_000

_TIER_BPS: dict[FeeTier, int] = {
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
    """Deduct a basis-point fee and split net cents pro-rata across positive integer weights."""
    if gross_cents < 0:
        raise ValueError(f"gross_cents must be non-negative, got {gross_cents}")
    if len(weights) == 0:
        raise ValueError("weights must not be empty")
    if any(w <= 0 for w in weights):
        raise ValueError("all weights must be positive integers (> 0)")

    tier_bps = _TIER_BPS.get(tier)
    if tier_bps is None:
        raise ValueError(f"unsupported fee tier: {tier!r}")

    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = [(net_cents * w) // total_weight for w in weights]
    rem = net_cents - sum(base_shares)
    shares_cents = tuple(
        base + (1 if i < rem else 0)
        for i, base in enumerate(base_shares)
    )

    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
