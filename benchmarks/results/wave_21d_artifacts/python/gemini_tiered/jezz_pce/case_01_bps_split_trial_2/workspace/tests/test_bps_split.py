"""Property-based and unit falsification tests for bps_split."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation


def _assert_invalid_inputs_rejected(tier: FeeTier) -> None:
    """Verify negative gross_cents, empty weights, and non-positive weights raise."""
    err_types = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(err_types):
        allocate_payout(-1, tier, (1,))
    with pytest.raises(err_types):
        allocate_payout(100, tier, ())
    with pytest.raises(err_types):
        allocate_payout(100, tier, (1, 0, 2))
    with pytest.raises(err_types):
        allocate_payout(100, tier, (1, -5))


def test_fee_tier_schedule() -> None:
    """Verify all five FeeTier enum values and basis-point mappings."""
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


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=1, max_size=32).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Exact integer-cent fee deduction and total conservation."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=32).map(tuple),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-002: Remainder +1 cent allocation to indices 0..rem-1 and invalid input rejection."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * w) // total_weight for w in weights)
    rem = result.net_cents - sum(base_shares)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _assert_invalid_inputs_rejected(tier)


@given(
    negative_gross=st.integers(max_value=-1),
    tier=st.sampled_from(list(FeeTier)),
    bad_weight=st.integers(max_value=0),
)
def test_invalid_inputs_fuzz(
    negative_gross: int,
    tier: FeeTier,
    bad_weight: int,
) -> None:
    """Fuzz negative gross_cents and non-positive weights to confirm rejection."""
    err_types = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(err_types):
        allocate_payout(negative_gross, tier, (1,))
    with pytest.raises(err_types):
        allocate_payout(1_000, tier, (bad_weight,))
    with pytest.raises(err_types):
        allocate_payout(1_000, tier, (10, bad_weight, 5))
