from bps_split.contracts import TIER_BPS, FeeTier, SplitAllocation

_BPS_DENOMINATOR: int = 10_000


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Compute exact integer-cent fee and pro-rata recipient shares."""
    if gross_cents < 0:
        raise ValueError(f"gross_cents must be non-negative, got {gross_cents}")
    if len(weights) == 0:
        raise ValueError("weights must not be empty")
    if any(w <= 0 for w in weights):
        raise ValueError(f"all weights must be positive integers (> 0), got {weights}")

    tier_bps = TIER_BPS.get(tier)
    if tier_bps is None:
        raise ValueError(f"unsupported fee tier: {tier!r}")

    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    shares = [(net_cents * w) // total_weight for w in weights]
    rem = net_cents - sum(shares)
    for idx in range(rem):
        shares[idx] += 1

    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=tuple(shares),
    )
