"""Falsification tests for bps_split fee deduction and pro-rata allocation."""

from hypothesis import given
from hypothesis import strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation


def _assert_invalid_inputs_raise() -> None:
    """Verify negative gross_cents, empty weights, and non-positive weights raise."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(-1, FeeTier.RETAIL, (1, 2))
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(100, FeeTier.PLUS, ())
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(100, FeeTier.PRIME, (1, 0, 2))
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(100, FeeTier.SOVEREIGN, (2, -5))


def test_fee_tier_values_and_bps() -> None:
    """Verify FeeTier string values and basis-point schedule."""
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
    weights=st.lists(
        st.integers(min_value=1, max_value=100_000),
        min_size=1,
        max_size=64,
    ).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact integer fee calculation and total cent conservation."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_bps = FEE_TIER_BPS[tier]
    expected_fee = (gross_cents * expected_bps) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(
        st.integers(min_value=1, max_value=100_000),
        min_size=1,
        max_size=64,
    ).map(tuple),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify +1 cent remainder distribution and rejection of invalid inputs."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * w) // total_weight for w in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0)
        for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _assert_invalid_inputs_raise()
