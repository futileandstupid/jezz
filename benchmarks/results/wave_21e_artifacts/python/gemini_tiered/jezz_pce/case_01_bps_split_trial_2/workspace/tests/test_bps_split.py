"""Falsification tests for five-tier basis-point fee deduction and payout splitting."""

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation


def _expect_rejected_allocation(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Assert that invalid allocation inputs raise a validation or contract error."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        allocate_payout(gross_cents, tier, weights)


def test_fee_tier_schedule_values() -> None:
    """Verify all five FeeTier enum values and basis-point rates."""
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
    weights=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=1, max_size=32).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Fee deduction and pro-rata shares conserve exact integer cents."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert all(share >= 0 for share in result.shares_cents)


@given(
    gross_cents=st.integers(min_value=0, max_value=10**12),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=1, max_size=32).map(tuple),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-002: Remainder cents go to indices 0..rem-1 and invalid inputs raise."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * w) // total_weight for w in weights)
    rem = result.net_cents - sum(base_shares)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _expect_rejected_allocation(-1 - gross_cents, tier, weights)
    _expect_rejected_allocation(gross_cents, tier, ())
    _expect_rejected_allocation(gross_cents, tier, (0, *weights))
    _expect_rejected_allocation(gross_cents, tier, (-1, *weights))
