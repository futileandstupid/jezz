"""Exact-integer payout fee deduction and remainder-conserving pro-rata allocator."""

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: int = 10_000

TIER_BPS: dict[FeeTier, int] = {
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
}


def _validate_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> int:
    """Validate payout inputs and resolve the tier's basis-points rate."""
    if gross_cents < 0:
        raise ValueError("gross_cents must be non-negative")
    if len(weights) == 0:
        raise ValueError("weights must not be empty")
    if any(weight <= 0 for weight in weights):
        raise ValueError("all weights must be positive integers")
    if tier not in TIER_BPS:
        raise ValueError(f"unsupported fee tier: {tier!r}")
    return TIER_BPS[tier]


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Compute exact-integer fee deduction and pro-rata cent shares across weights."""
    tier_bps = _validate_inputs(gross_cents, tier, weights)

    fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = [(net_cents * weight) // total_weight for weight in weights]
    remainder = net_cents - sum(base_shares)
    shares_cents = tuple(
        share + (1 if idx < remainder else 0)
        for idx, share in enumerate(base_shares)
    )

    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
