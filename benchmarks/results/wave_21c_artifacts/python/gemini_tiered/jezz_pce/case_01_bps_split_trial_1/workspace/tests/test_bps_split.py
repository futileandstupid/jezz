"""Falsification tests for basis-point fee deduction and pro-rata cent split."""

from __future__ import annotations

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from bps_split.allocator import allocate_payout
from bps_split.contracts import BPS_DENOMINATOR, FEE_TIER_BPS, FeeTier, SplitAllocation


def _assert_invalid_payout_rejected(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Assert invalid gross_cents or weights raise a guard or validation error."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(min_value=0, max_value=10**12),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(
        st.integers(min_value=1, max_value=10**6),
        min_size=1,
        max_size=32,
    ).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact integer fee deduction and total cent conservation."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // BPS_DENOMINATOR
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10**9),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(
        st.integers(min_value=1, max_value=10**4),
        min_size=1,
        max_size=16,
    ).map(tuple),
    bad_gross=st.integers(min_value=-(10**6), max_value=-1),
    bad_weight=st.integers(min_value=-(10**4), max_value=0),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    bad_gross: int,
    bad_weight: int,
) -> None:
    """Verify +1 remainder cent distribution and rejection of invalid inputs."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * w) // total_weight for w in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares

    _assert_invalid_payout_rejected(bad_gross, tier, weights)
    _assert_invalid_payout_rejected(gross_cents, tier, ())
    _assert_invalid_payout_rejected(gross_cents, tier, (bad_weight,))
    _assert_invalid_payout_rejected(gross_cents, tier, (*weights, bad_weight))


def test_fee_tier_bps_and_examples() -> None:
    """Verify all five fee tiers and deterministic split examples."""
    assert FeeTier.RETAIL.value == "retail"
    assert FeeTier.PLUS.value == "plus"
    assert FeeTier.PRIME.value == "prime"
    assert FeeTier.SOVEREIGN.value == "sovereign"
    assert FeeTier.INTERNAL.value == "internal"
    assert FEE_TIER_BPS[FeeTier.RETAIL] == 35
    assert FEE_TIER_BPS[FeeTier.PLUS] == 20
    assert FEE_TIER_BPS[FeeTier.PRIME] == 10
    assert FEE_TIER_BPS[FeeTier.SOVEREIGN] == 3
    assert FEE_TIER_BPS[FeeTier.INTERNAL] == 0

    res = allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))
    assert res.fee_cents == 0
    assert res.net_cents == 100
    assert res.shares_cents == (34, 33, 33)
