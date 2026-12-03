"""Falsification tests for five-tier basis-point fee deduction and payout splitting."""

from __future__ import annotations

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation

_GROSS_CENTS = st.integers(min_value=0, max_value=10_000_000_000)
_TIERS = st.sampled_from(list(FeeTier))
_WEIGHTS = st.lists(st.integers(min_value=1, max_value=100_000), min_size=1, max_size=32).map(tuple)


def _assert_remainder_allocation(
    shares_cents: tuple[int, ...],
    net_cents: int,
    weights: tuple[int, ...],
) -> None:
    """Assert each share equals base_i plus 1 cent for indices below rem."""
    total_weight = sum(weights)
    base_shares = tuple((net_cents * w) // total_weight for w in weights)
    rem = net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert shares_cents == expected_shares


def _assert_invalid_inputs_rejected() -> None:
    """Assert negative gross_cents, empty weights, and non-positive weights fail."""
    invalid_exc = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(invalid_exc):
        allocate_payout(-1, FeeTier.RETAIL, (1,))
    with pytest.raises(invalid_exc):
        allocate_payout(100, FeeTier.PLUS, ())
    with pytest.raises(invalid_exc):
        allocate_payout(100, FeeTier.PRIME, (1, 0))
    with pytest.raises(invalid_exc):
        allocate_payout(100, FeeTier.SOVEREIGN, (-2, 3))


def test_fee_tier_values_and_bps_mapping() -> None:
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


@given(gross_cents=_GROSS_CENTS, tier=_TIERS, weights=_WEIGHTS)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact integer fee deduction and full cent conservation."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    tier_bps = FEE_TIER_BPS[tier]
    expected_fee = (gross_cents * tier_bps) // 10_000
    expected_net = gross_cents - expected_fee
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert len(result.shares_cents) == len(weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(gross_cents=_GROSS_CENTS, tier=_TIERS, weights=_WEIGHTS)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify +1 remainder cent distribution and rejection of invalid inputs."""
    result = allocate_payout(gross_cents, tier, weights)
    _assert_remainder_allocation(result.shares_cents, result.net_cents, weights)
    _assert_invalid_inputs_rejected()
