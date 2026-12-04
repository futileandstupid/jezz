"""Falsification tests for bps_split fee deduction and pro-rata cent allocation."""

from __future__ import annotations

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from bps_split.allocator import allocate_payout
from bps_split.contracts import BPS_DENOMINATOR, FEE_TIER_BPS, FeeTier, SplitAllocation

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_GROSS_CENTS = st.integers(min_value=0, max_value=10**12)
_TIERS = st.sampled_from(tuple(FeeTier))
_WEIGHTS = st.lists(st.integers(min_value=1, max_value=10**6), min_size=1, max_size=32).map(tuple)


def _check_invalid_inputs() -> None:
    """Verify allocate_payout rejects negative gross_cents, empty weights, and non-positive weights."""
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(-1, FeeTier.RETAIL, (1, 2))
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, FeeTier.PLUS, ())
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, FeeTier.PRIME, (1, 0, 2))
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(100, FeeTier.SOVEREIGN, (1, -5))


def test_fee_tier_rates_and_values() -> None:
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


@given(gross_cents=_GROSS_CENTS, tier=_TIERS, weights=_WEIGHTS)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Fee matches floor bps and fee_cents + sum(shares_cents) == gross_cents."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // BPS_DENOMINATOR
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert all(share >= 0 for share in result.shares_cents)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(gross_cents=_GROSS_CENTS, tier=_TIERS, weights=_WEIGHTS)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-002: Remainder cents go +1 to indices 0..rem-1 and invalid inputs raise."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _check_invalid_inputs()


@given(
    bad_gross=st.integers(max_value=-1),
    tier=_TIERS,
    bad_weight=st.integers(max_value=0),
)
def test_invalid_inputs_rejected(bad_gross: int, tier: FeeTier, bad_weight: int) -> None:
    """Reject negative gross_cents and any non-positive weight across all tiers."""
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(bad_gross, tier, (1,))
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(1_000, tier, (1, bad_weight))
    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(1_000, tier, ())
