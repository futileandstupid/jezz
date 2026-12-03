"""Falsification tests for five-tier basis-point fee deduction and pro-rata cent splitting."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation

type _ExpectedError = tuple[type[Exception], ...]
_INPUT_ERRORS: _ExpectedError = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _assert_invalid_inputs_raise(tier: FeeTier) -> None:
    with pytest.raises(_INPUT_ERRORS):
        allocate_payout(-1, tier, (1,))
    with pytest.raises(_INPUT_ERRORS):
        allocate_payout(100, tier, ())
    with pytest.raises(_INPUT_ERRORS):
        allocate_payout(100, tier, (1, 0, 2))
    with pytest.raises(_INPUT_ERRORS):
        allocate_payout(100, tier, (-3, 5))


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=1, max_size=32).map(tuple),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert isinstance(result, SplitAllocation)
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=32).map(tuple),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    total_weight = sum(weights)
    base_shares = tuple((result.net_cents * weight) // total_weight for weight in weights)
    rem = result.net_cents - sum(base_shares)
    assert 0 <= rem < len(weights)
    expected_shares = tuple(
        base_shares[idx] + (1 if idx < rem else 0) for idx in range(len(weights))
    )
    assert result.shares_cents == expected_shares
    _assert_invalid_inputs_raise(tier)


@given(
    gross_cents=st.integers(max_value=-1),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=1_000), min_size=1, max_size=8).map(tuple),
)
def test_negative_gross_cents_rejected(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    with pytest.raises(_INPUT_ERRORS):
        allocate_payout(gross_cents, tier, weights)


@given(
    gross_cents=st.integers(min_value=0, max_value=1_000_000),
    tier=st.sampled_from(FeeTier),
    bad_weight=st.integers(max_value=0),
    prefix=st.lists(st.integers(min_value=1, max_value=1_000), min_size=0, max_size=4),
    suffix=st.lists(st.integers(min_value=1, max_value=1_000), min_size=0, max_size=4),
)
def test_non_positive_weights_rejected(
    gross_cents: int,
    tier: FeeTier,
    bad_weight: int,
    prefix: list[int],
    suffix: list[int],
) -> None:
    weights = tuple([*prefix, bad_weight, *suffix])
    with pytest.raises(_INPUT_ERRORS):
        allocate_payout(gross_cents, tier, weights)
