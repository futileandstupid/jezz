"""Property-based and unit falsification tests for bps_split."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation

_WEIGHTS_STRATEGY = st.lists(
    st.integers(min_value=1, max_value=10_000),
    min_size=1,
    max_size=32,
).map(tuple)


def _assert_allocation_conserves(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact fee deduction and full gross conservation."""
    allocation = allocate_payout(gross_cents, tier, weights)
    assert isinstance(allocation, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert allocation.fee_cents == expected_fee
    assert allocation.net_cents == gross_cents - expected_fee
    assert len(allocation.shares_cents) == len(weights)
    assert allocation.fee_cents + sum(allocation.shares_cents) == gross_cents


def _assert_remainder_distribution(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify pro-rata base shares and +1 cent remainder allocation."""
    allocation = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple(
        (allocation.net_cents * weight) // total_weight for weight in weights
    )
    remainder = allocation.net_cents - sum(base_shares)
    assert 0 <= remainder < len(weights)
    expected_shares = tuple(
        base + (1 if idx < remainder else 0)
        for idx, base in enumerate(base_shares)
    )
    assert allocation.shares_cents == expected_shares


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=_WEIGHTS_STRATEGY,
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Exact integer fee deduction and full cent conservation."""
    _assert_allocation_conserves(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=_WEIGHTS_STRATEGY,
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-002: Remainder +1 allocation to indices 0..rem-1 and invalid input rejection."""
    _assert_remainder_distribution(gross_cents, tier, weights)

    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        allocate_payout(-1, tier, weights)

    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        allocate_payout(gross_cents, tier, ())

    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        allocate_payout(gross_cents, tier, (0, *weights))

    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        allocate_payout(gross_cents, tier, (*weights, -5))


def test_fee_tier_rates_and_split_contract() -> None:
    """Verify FeeTier enum values, bps rates, and SplitAllocation invariant."""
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

    with pytest.raises((ValueError, TypeError)):
        SplitAllocation(fee_cents=1, net_cents=10, shares_cents=(5, 4))
