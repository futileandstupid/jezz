"""Exact-integer basis-point fee deduction and pro-rata payout allocator."""

from bps_split.contracts import TIER_BPS, FeeTier, SplitAllocation

_BPS_DENOMINATOR = 10_000


def _validate_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> int:
    """Validate payout inputs and return the basis-point rate for the tier."""
    if isinstance(gross_cents, bool) or not isinstance(gross_cents, int) or gross_cents < 0:
        raise ValueError("gross_cents must be a non-negative integer")

    if not isinstance(tier, FeeTier) or tier not in TIER_BPS:
        raise ValueError(f"Unsupported fee tier: {tier!r}")

    if len(weights) == 0:
        raise ValueError("weights must contain at least one positive integer")

    for idx, weight in enumerate(weights):
        if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
            raise ValueError(f"weights[{idx}] must be a positive integer, got {weight!r}")

    return TIER_BPS[tier]


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Deduct a tiered basis-point fee and allocate net cents pro-rata by weights."""
    tier_bps = _validate_inputs(gross_cents, tier, weights)

    fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents

    total_weight = sum(weights)
    base_shares = [(net_cents * weight) // total_weight for weight in weights]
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
