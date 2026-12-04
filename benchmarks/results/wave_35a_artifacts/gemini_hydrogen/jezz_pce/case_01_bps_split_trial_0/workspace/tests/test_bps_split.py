"""Falsification tests for five-tier basis-point fee deduction and pro-rata splits."""

from types import MappingProxyType
from typing import Final

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError

_TIER_BPS: Final[MappingProxyType[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)

_EXPECTED_ERRORS: Final[tuple[type[Exception], ...]] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _assert_remainder_distribution(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify +1 remainder cent allocation to indices 0 .. rem - 1."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0)
        for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares


def _assert_invalid_inputs_raise(
    tier: FeeTier,
    bad_gross: int,
    bad_weight: int,
    valid_weights: tuple[int, ...],
) -> None:
    """Verify negative gross, empty weights, and non-positive weights raise."""
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(bad_gross, tier, valid_weights)
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, tier, ())
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, tier, (bad_weight,))
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, tier, (1, bad_weight))


@given(
    gross_cents=st.integers(min_value=0, max_value=10**12),
    tier=st.sampled_from(tuple(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=10**6), min_size=1, max_size=32).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact fee calculation and cent conservation across all tiers and weights."""
    result = allocate_payout(gross_cents, tier, weights)
    expected_fee = (gross_cents * _TIER_BPS[tier]) // 10_000
    expected_net = gross_cents - expected_fee
    assert isinstance(result, SplitAllocation)
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert len(result.shares_cents) == len(weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == expected_net


@given(
    gross_cents=st.integers(min_value=0, max_value=10**12),
    tier=st.sampled_from(tuple(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=10**6), min_size=1, max_size=32).map(tuple),
    bad_gross=st.integers(min_value=-10**9, max_value=-1),
    bad_weight=st.integers(min_value=-10**6, max_value=0),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    bad_gross: int,
    bad_weight: int,
) -> None:
    """Verify remainder cent allocation and rejection of invalid gross or weights."""
    _assert_remainder_distribution(gross_cents, tier, weights)
    _assert_invalid_inputs_raise(tier, bad_gross, bad_weight, weights)
