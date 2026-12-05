"""Falsification tests for five-tier basis-point fee deduction and payout splits."""

from types import MappingProxyType
from typing import Final

from hypothesis import given
from hypothesis import strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation

_EXPECTED_TIERS: Final[MappingProxyType[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    },
)

_INVALID_EXC: Final[tuple[type[Exception], ...]] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def test_fee_tier_values_and_rates() -> None:
    """Verify StrEnum literal values and basis-point rates for all five tiers."""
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
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=10**6), min_size=1, max_size=32).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact fee deduction and integer-cent conservation across all tiers."""
    tier_bps = FEE_TIER_BPS[tier]
    assert tier_bps == _EXPECTED_TIERS[tier]
    result = allocate_payout(gross_cents=gross_cents, tier=tier, weights=weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * tier_bps) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == result.net_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10**12),
    tier=st.sampled_from(list(FeeTier)),
    weights=st.lists(st.integers(min_value=1, max_value=10**6), min_size=1, max_size=32).map(tuple),
    bad_weight=st.integers(min_value=-1000, max_value=0),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    bad_weight: int,
) -> None:
    """Verify +1 remainder allocation to prefix indices and rejection of invalid inputs."""
    result = allocate_payout(gross_cents=gross_cents, tier=tier, weights=weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    rem = result.net_cents - sum(base_shares)
    expected_shares = tuple(
        base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares)
    )
    assert result.shares_cents == expected_shares

    with pytest.raises(_INVALID_EXC):
        allocate_payout(gross_cents=-(gross_cents + 1), tier=tier, weights=weights)
    with pytest.raises(_INVALID_EXC):
        allocate_payout(gross_cents=gross_cents, tier=tier, weights=())
    with pytest.raises(_INVALID_EXC):
        allocate_payout(gross_cents=gross_cents, tier=tier, weights=(*weights, bad_weight))
