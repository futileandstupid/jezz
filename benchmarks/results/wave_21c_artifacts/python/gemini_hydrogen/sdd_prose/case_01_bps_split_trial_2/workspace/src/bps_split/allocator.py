from bps_split.contracts import BPS_DENOMINATOR, TIER_BPS, FeeTier, SplitAllocation


def _validate_inputs(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> int:
    """Validate allocation inputs and return the tier's basis points."""
    if isinstance(gross_cents, bool) or not isinstance(gross_cents, int):
        raise ValueError(f"gross_cents must be an integer, got {gross_cents!r}")
    if gross_cents < 0:
        raise ValueError(f"gross_cents must be non-negative, got {gross_cents}")
    if len(weights) == 0:
        raise ValueError("weights must not be empty")
    for idx, weight in enumerate(weights):
        if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
            raise ValueError(
                f"all weights must be positive integers, got {weight!r} at index {idx}"
            )
    if tier not in TIER_BPS:
        raise ValueError(f"unsupported fee tier: {tier!r}")
    return TIER_BPS[tier]


def _distribute_net(net_cents: int, weights: tuple[int, ...]) -> tuple[int, ...]:
    """Split net_cents pro-rata across positive weights, conserving every cent."""
    total_weight = sum(weights)
    base_shares = [(net_cents * weight) // total_weight for weight in weights]
    rem = net_cents - sum(base_shares)
    return tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Deduct tier basis-point fee from gross_cents and split net_cents pro-rata."""
    tier_bps = _validate_inputs(gross_cents, tier, weights)
    fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
    net_cents = gross_cents - fee_cents
    shares_cents = _distribute_net(net_cents, weights)
    return SplitAllocation(
        fee_cents=fee_cents,
        net_cents=net_cents,
        shares_cents=shares_cents,
    )
