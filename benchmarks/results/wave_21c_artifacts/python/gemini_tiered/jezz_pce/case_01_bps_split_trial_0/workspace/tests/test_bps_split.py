"""Falsification tests for five-tier basis-point fee deduction and pro-rata cent splitting."""

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation

_REJECTED_EXCEPTIONS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_remainder_distribution(
    gross_cents: int, tier: FeeTier, weights: tuple[int, ...]
) -> None:
    """Verify remainder cents are distributed +1 per index from 0 to rem - 1."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    rem = result.net_cents - sum(base_shares)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares


def _assert_invalid_inputs_rejected(
    neg_gross: int, tier: FeeTier, bad_weight: int
) -> None:
    """Verify negative gross_cents, empty weights, and non-positive weights raise."""
    with pytest.raises(_REJECTED_EXCEPTIONS):
        allocate_payout(neg_gross, tier, (1,))
    with pytest.raises(_REJECTED_EXCEPTIONS):
        allocate_payout(100, tier, ())
    with pytest.raises(_REJECTED_EXCEPTIONS):
        allocate_payout(100, tier, (1, bad_weight))


def test_fee_tier_rates_and_values() -> None:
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


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=1, max_size=25).map(
        tuple
    ),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int, tier: FeeTier, weights: tuple[int, ...]
) -> None:
    """Verify exact integer fee deduction and full conservation of gross_cents."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert all(share >= 0 for share in result.shares_cents)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=20).map(
        tuple
    ),
    neg_gross=st.integers(min_value=-1_000_000, max_value=-1),
    bad_weight=st.integers(min_value=-1_000_000, max_value=0),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    neg_gross: int,
    bad_weight: int,
) -> None:
    """Verify remainder cent distribution and rejection of invalid inputs."""
    _assert_remainder_distribution(gross_cents, tier, weights)
    _assert_invalid_inputs_rejected(neg_gross, tier, bad_weight)
