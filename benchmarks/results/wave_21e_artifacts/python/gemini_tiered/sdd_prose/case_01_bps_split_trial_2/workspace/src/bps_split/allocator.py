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
    """Calculate tiered bps fee and pro-rata integer-cent shares conserving gross_cents."""
    if isinstance(gross_cents, bool) or not isinstance(gross_cents, int) or gross_cents < 0:
        raise ValueError(f"gross_cents must be a non-negative integer; got {gross_cents!r}")
    if not isinstance(tier, FeeTier) or tier not in TIER_BPS:
        raise ValueError(f"Unsupported fee tier: {tier!r}")
    if len(weights) == 0:
        raise ValueError("weights must be a non-empty tuple of positive integers")
    if any(isinstance(w, bool) or not isinstance(w, int) or w <= 0 for w in weights):
        raise ValueError(f"all weights must be positive integers; got {weights!r}")

    tier_bps = TIER_BPS[tier]
    fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = tuple((net_cents * w) // total_weight for w in weights)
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
