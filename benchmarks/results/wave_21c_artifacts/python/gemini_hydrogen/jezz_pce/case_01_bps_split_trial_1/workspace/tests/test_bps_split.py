"""Falsification tests for five-tier basis-point fee deduction and pro-rata cent splitting."""

import icontract
import pytest
from hypothesis import given, strategies as st

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError


def _assert_invalid_inputs_rejected() -> None:
    """Verify negative gross_cents, empty weights, and non-positive weights raise."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(-1, FeeTier.RETAIL, (1,))
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(100, FeeTier.PLUS, ())
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(100, FeeTier.PRIME, (1, 0, 2))
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(100, FeeTier.SOVEREIGN, (1, -3))


def test_fee_tier_enum_and_bps_rates() -> None:
    """FeeTier values and basis-point rates match specification."""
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
    """Fee deduction and pro-rata shares conserve exact integer cents."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    tier_bps = FEE_TIER_BPS[tier]
    expected_fee = (gross_cents * tier_bps) // 10_000
    expected_net = gross_cents - expected_fee
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert len(result.shares_cents) == len(weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert all(share >= 0 for share in result.shares_cents)


@given(
    gross_cents=st.integers(min_value=0, max_value=10**12),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(
        st.integers(min_value=1, max_value=10**6),
        min_size=1,
        max_size=32,
    ).map(tuple),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Remainder cents go +1 to indices 0..rem-1 and invalid inputs raise."""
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
    bad_gross=st.integers(min_value=-10**9, max_value=-1),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(
        st.integers(min_value=1, max_value=100),
        min_size=1,
        max_size=8,
    ).map(tuple),
)
def test_negative_gross_cents_rejected(
    bad_gross: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Any negative gross_cents raises an exception."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(bad_gross, tier, weights)
