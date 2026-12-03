"""Falsification tests for bps_split fee deduction and pro-rata cent allocation."""

from types import MappingProxyType
from typing import Final

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

_TIER_BPS: Final[MappingProxyType[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)

_EXPECTED_ERRORS: Final = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _verify_conservation(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    allocation: SplitAllocation,
) -> None:
    """Verify exact fee calculation and cent conservation."""
    tier_bps = _TIER_BPS[tier]
    expected_fee = (gross_cents * tier_bps) // 10_000
    expected_net = gross_cents - expected_fee
    assert allocation.fee_cents == expected_fee
    assert allocation.net_cents == expected_net
    assert len(allocation.shares_cents) == len(weights)
    assert sum(allocation.shares_cents) == expected_net
    assert allocation.fee_cents + sum(allocation.shares_cents) == gross_cents


def _verify_remainder_allocation(
    weights: tuple[int, ...],
    allocation: SplitAllocation,
) -> None:
    """Verify remainder cents are distributed +1 to indices 0 .. rem - 1."""
    total_weight = sum(weights)
    base_shares = tuple((allocation.net_cents * weight) // total_weight for weight in weights)
    rem = allocation.net_cents - sum(base_shares)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert 0 <= rem < len(weights)
    assert allocation.shares_cents == expected_shares


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=50).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Fee deduction and pro-rata shares conserve exact integer cents."""
    allocation = allocate_payout(gross_cents, tier, weights)
    _verify_conservation(gross_cents, tier, weights, allocation)


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=50).map(tuple),
    bad_gross=st.integers(min_value=-1_000_000, max_value=-1),
    bad_weight=st.integers(min_value=-1_000, max_value=0),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    bad_gross: int,
    bad_weight: int,
) -> None:
    """INV-002: Remainder goes to indices 0..rem-1 and invalid inputs raise."""
    allocation = allocate_payout(gross_cents, tier, weights)
    _verify_remainder_allocation(weights, allocation)

    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(bad_gross, tier, weights)

    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(gross_cents, tier, ())

    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(gross_cents, tier, (bad_weight,))

    with pytest.raises(_EXPECTED_ERRORS):
        allocate_payout(gross_cents, tier, (*weights, bad_weight))
