"""Falsification tests for five-tier basis-point fee deduction and pro-rata splits."""

import icontract
import pytest
from hypothesis import given, strategies as st

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError

_EXC_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_invalid_inputs_rejected() -> None:
    """Verify negative gross amounts, empty weights, and non-positive weights raise."""
    invalid_cases: tuple[tuple[int, FeeTier, tuple[int, ...]], ...] = (
        (-1, FeeTier.RETAIL, (1, 2)),
        (100, FeeTier.PLUS, ()),
        (100, FeeTier.PRIME, (0, 1)),
        (100, FeeTier.SOVEREIGN, (2, -3)),
    )
    for gross_cents, tier, weights in invalid_cases:
        with pytest.raises(_EXC_TYPES):
            allocate_payout(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(min_value=0, max_value=10**12),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=10**6), min_size=1, max_size=32).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Fee matches floor bps formula and fee plus shares equals gross."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert all(share >= 0 for share in result.shares_cents)


@given(
    gross_cents=st.integers(min_value=0, max_value=10**9),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=10**4), min_size=1, max_size=24).map(tuple),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-002: Remainder cents go +1 to indices 0..rem-1 and invalid inputs raise."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _assert_invalid_inputs_rejected()


def test_fee_tier_bps_mapping() -> None:
    """Verify all five FeeTier enum values and their basis-point rates."""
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
