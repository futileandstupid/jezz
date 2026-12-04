"""Falsification tests for bps_split fee deduction and pro-rata cent allocation."""

from hypothesis import given, strategies as st
import icontract
import pytest

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError


def _assert_invalid_rejected(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Assert invalid gross_cents or weights raise a validation error."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(
        st.integers(min_value=1, max_value=1_000_000),
        min_size=1,
        max_size=64,
    ),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: list[int],
) -> None:
    """Verify exact integer fee calculation and total cent conservation."""
    weight_tuple = tuple(weights)
    result: SplitAllocation = allocate_payout(gross_cents, tier, weight_tuple)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weight_tuple)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(
        st.integers(min_value=1, max_value=1_000_000),
        min_size=1,
        max_size=64,
    ),
    bad_gross=st.integers(min_value=-1_000_000, max_value=-1),
    bad_weight=st.integers(min_value=-1_000_000, max_value=0),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: list[int],
    bad_gross: int,
    bad_weight: int,
) -> None:
    """Verify +1 cent remainder distribution and rejection of invalid inputs."""
    weight_tuple = tuple(weights)
    result = allocate_payout(gross_cents, tier, weight_tuple)
    total_weight = sum(weight_tuple)
    base_shares = tuple((result.net_cents * w) // total_weight for w in weight_tuple)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weight_tuple)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _assert_invalid_rejected(bad_gross, tier, weight_tuple)
    _assert_invalid_rejected(gross_cents, tier, ())
    _assert_invalid_rejected(gross_cents, tier, (bad_weight,))
    _assert_invalid_rejected(gross_cents, tier, (*weight_tuple, bad_weight))


def test_fee_tier_schedule_and_exact_examples() -> None:
    """Verify canonical FeeTier enum values, bps rates, and deterministic splits."""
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
    retail_split = allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))
    assert retail_split.fee_cents == 35
    assert retail_split.net_cents == 9_965
    assert retail_split.shares_cents == (3_322, 3_322, 3_321)
    zero_split = allocate_payout(0, FeeTier.INTERNAL, (5, 10))
    assert zero_split.fee_cents == 0
    assert zero_split.net_cents == 0
    assert zero_split.shares_cents == (0, 0)
