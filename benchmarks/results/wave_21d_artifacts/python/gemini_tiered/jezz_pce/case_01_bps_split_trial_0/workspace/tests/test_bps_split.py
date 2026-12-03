"""Property-based and boundary falsification tests for bps_split."""

import icontract
from hypothesis import given
from hypothesis import strategies as st
import pytest

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_invalid_inputs_rejected() -> None:
    """Assert negative gross_cents, empty weights, and non-positive weights raise."""
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(-1, FeeTier.RETAIL, (1,))
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, FeeTier.RETAIL, ())
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, FeeTier.RETAIL, (1, 0))
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, FeeTier.RETAIL, (1, -5))


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=100_000), min_size=1, max_size=32).map(
        tuple
    ),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int, tier: FeeTier, weights: tuple[int, ...]
) -> None:
    """Verify fee_cents and shares_cents conserve gross_cents via exact integer arithmetic."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=24).map(
        tuple
    ),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int, tier: FeeTier, weights: tuple[int, ...]
) -> None:
    """Verify +1 remainder allocation to prefix indices and rejection of invalid inputs."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * w) // total_weight for w in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _assert_invalid_inputs_rejected()


@given(
    gross_cents=st.integers(max_value=-1),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=1_000), min_size=1, max_size=8).map(tuple),
)
def test_negative_gross_cents_rejected(
    gross_cents: int, tier: FeeTier, weights: tuple[int, ...]
) -> None:
    """Verify any negative gross_cents raises an expected validation/contract error."""
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(min_value=0, max_value=1_000_000),
    tier=st.sampled_from(FeeTier),
    bad_weight=st.integers(max_value=0),
)
def test_non_positive_weights_rejected(
    gross_cents: int, tier: FeeTier, bad_weight: int
) -> None:
    """Verify any weight <= 0 raises an expected validation/contract error."""
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(gross_cents, tier, (1, bad_weight, 2))


def test_fee_tier_values_and_zero_gross() -> None:
    """Verify all five FeeTier enum values, bps rates, and zero gross_cents boundary."""
    assert FeeTier.RETAIL.value == "retail"
    assert FeeTier.PLUS.value == "plus"
    assert FeeTier.PRIME.value == "prime"
    assert FeeTier.SOVEREIGN.value == "sovereign"
    assert FeeTier.INTERNAL.value == "internal"
    assert FEE_TIER_BPS[FeeTier.RETAIL] == 35
    assert FEE_TIER_BPS[FeeTier.INTERNAL] == 0
    zero_result = allocate_payout(0, FeeTier.RETAIL, (3, 7))
    assert zero_result.fee_cents == 0
    assert zero_result.net_cents == 0
    assert zero_result.shares_cents == (0, 0)
