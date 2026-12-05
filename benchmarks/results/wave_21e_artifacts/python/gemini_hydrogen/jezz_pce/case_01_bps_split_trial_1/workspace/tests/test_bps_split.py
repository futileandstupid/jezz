"""Falsification tests for five-tier basis-point fee deduction and pro-rata cent split."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation

_POSITIVE_WEIGHTS_ST = st.lists(
    st.integers(min_value=1, max_value=10_000),
    min_size=1,
    max_size=32,
).map(tuple)


def _assert_invalid_inputs_rejected() -> None:
    """Verify negative gross_cents, empty weights, and non-positive weights raise."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        allocate_payout(-1, FeeTier.RETAIL, (1,))
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        allocate_payout(1_000, FeeTier.PLUS, ())
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        allocate_payout(1_000, FeeTier.PRIME, (0, 5))
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        allocate_payout(1_000, FeeTier.SOVEREIGN, (3, -2))


def test_fee_tier_contracts() -> None:
    """Verify FeeTier StrEnum values and basis-point mapping match specification."""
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
    tier=st.sampled_from(FeeTier),
    weights=_POSITIVE_WEIGHTS_ST,
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """INV-001: Exact integer fee deduction and cent conservation across all tiers."""
    result: SplitAllocation = allocate_payout(gross_cents, tier, weights)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    expected_net = gross_cents - expected_fee
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == expected_net
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=_POSITIVE_WEIGHTS_ST,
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
