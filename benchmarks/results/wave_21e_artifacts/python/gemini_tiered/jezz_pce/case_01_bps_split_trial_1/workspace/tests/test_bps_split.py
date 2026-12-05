"""Falsification and invariant tests for bps_split."""

from types import MappingProxyType
from typing import Final

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError

_EXPECTED_TIER_BPS: Final[MappingProxyType[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)

_EXPECTED_TIER_VALUES: Final[MappingProxyType[FeeTier, str]] = MappingProxyType(
    {
        FeeTier.RETAIL: "retail",
        FeeTier.PLUS: "plus",
        FeeTier.PRIME: "prime",
        FeeTier.SOVEREIGN: "sovereign",
        FeeTier.INTERNAL: "internal",
    }
)

_INVALID_EXCEPTIONS: Final = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _assert_invalid_inputs_rejected() -> None:
    with pytest.raises(_INVALID_EXCEPTIONS):
        allocate_payout(-1, FeeTier.RETAIL, (1, 2))
    with pytest.raises(_INVALID_EXCEPTIONS):
        allocate_payout(100, FeeTier.PLUS, ())
    with pytest.raises(_INVALID_EXCEPTIONS):
        allocate_payout(100, FeeTier.PRIME, (1, 0))
    with pytest.raises(_INVALID_EXCEPTIONS):
        allocate_payout(100, FeeTier.SOVEREIGN, (-3, 5))


def test_fee_tier_contracts() -> None:
    """Verify FeeTier string values and basis-point rates."""
    assert len(FeeTier) == 5
    for tier, expected_bps in _EXPECTED_TIER_BPS.items():
        assert FEE_TIER_BPS[tier] == expected_bps
        assert tier.value == _EXPECTED_TIER_VALUES[tier]


@settings(max_examples=200)
@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=32).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Exact integer fee deduction and cent conservation."""
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@settings(max_examples=200)
@given(
    gross_cents=st.integers(min_value=0, max_value=1_000_000),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=1_000), min_size=1, max_size=24).map(tuple),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-002: Remainder +1 cent allocation to indices 0..rem-1 and invalid input rejection."""
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares
    _assert_invalid_inputs_rejected()


@settings(max_examples=100)
@given(
    bad_gross=st.integers(max_value=-1),
    bad_weight=st.integers(max_value=0),
    tier=st.sampled_from(list(FeeTier)),
)
def test_invalid_inputs_fuzz(
    bad_gross: int,
    bad_weight: int,
    tier: FeeTier,
) -> None:
    """Fuzz negative gross_cents and non-positive weights."""
    with pytest.raises(_INVALID_EXCEPTIONS):
        allocate_payout(bad_gross, tier, (1, 2))
    with pytest.raises(_INVALID_EXCEPTIONS):
        allocate_payout(1_000, tier, (1, bad_weight))
