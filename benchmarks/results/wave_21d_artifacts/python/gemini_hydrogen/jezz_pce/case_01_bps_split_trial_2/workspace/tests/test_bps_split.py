"""Falsification tests for five-tier basis-point fee deduction and cent splitting."""

import icontract
import pytest
from hypothesis import given, strategies as st

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError


def _verify_remainder_allocation(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Assert base shares and +1 cent remainder distribution for indices 0 .. rem - 1."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    remainder = result.net_cents - sum(base_shares)
    assert 0 <= remainder < len(weights)
    expected_shares = tuple(
        base + (1 if idx < remainder else 0)
        for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares


def _verify_tier_bps_rates() -> None:
    """Assert all five FeeTier enum values and their exact basis-point rates."""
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


def _expect_invalid_inputs() -> None:
    """Assert negative gross_cents, empty weights, and non-positive weights raise."""
    expected_errors = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(expected_errors):
        allocate_payout(-1, FeeTier.RETAIL, (1, 2))
    with pytest.raises(expected_errors):
        allocate_payout(-100, FeeTier.INTERNAL, (1,))
    with pytest.raises(expected_errors):
        allocate_payout(1_000, FeeTier.PLUS, ())
    with pytest.raises(expected_errors):
        allocate_payout(1_000, FeeTier.PRIME, (0, 1))
    with pytest.raises(expected_errors):
        allocate_payout(1_000, FeeTier.SOVEREIGN, (2, -3, 1))


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(
        st.integers(min_value=1, max_value=1_000_000),
        min_size=1,
        max_size=25,
    ).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact fee deduction and integer-cent conservation across all tiers and weights."""
    result: SplitAllocation = allocate_payout(gross_cents, tier, weights)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert all(share >= 0 for share in result.shares_cents)


def test_remainder_and_invalid_inputs() -> None:
    """Verify exact remainder allocation on concrete cases and rejection of invalid inputs."""
    _verify_remainder_allocation(100, FeeTier.INTERNAL, (1, 1, 1))
    _verify_remainder_allocation(10_000, FeeTier.RETAIL, (1, 2, 2))
    _verify_remainder_allocation(10_000, FeeTier.SOVEREIGN, (3, 5, 7))
    _verify_tier_bps_rates()
    _expect_invalid_inputs()


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(
        st.integers(min_value=1, max_value=1_000_000),
        min_size=1,
        max_size=25,
    ).map(tuple),
)
def test_remainder_distribution_property(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify remainder cents are distributed +1 to indices 0 .. rem - 1."""
    _verify_remainder_allocation(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(max_value=-1),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(
        st.integers(min_value=1, max_value=1_000),
        min_size=1,
        max_size=10,
    ).map(tuple),
)
def test_negative_gross_cents_rejected(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Reject any negative gross_cents."""
    expected_errors = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(expected_errors):
        allocate_payout(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(min_value=0, max_value=1_000_000),
    tier=st.sampled_from(list(FeeTier)),
    bad_weight=st.integers(max_value=0),
)
def test_non_positive_weight_rejected(
    gross_cents: int,
    tier: FeeTier,
    bad_weight: int,
) -> None:
    """Reject any weights tuple containing a non-positive weight."""
    expected_errors = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(expected_errors):
        allocate_payout(gross_cents, tier, (1, bad_weight, 2))
