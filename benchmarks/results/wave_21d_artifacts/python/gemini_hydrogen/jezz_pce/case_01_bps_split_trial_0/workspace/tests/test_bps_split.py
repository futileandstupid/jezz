"""Falsification tests for basis-point fee deduction and pro-rata cent splitting."""

from hypothesis import given
from hypothesis import strategies as st
import icontract
import pytest

from bps_split.allocator import allocate_payout
from bps_split.contracts import FEE_TIER_BPS, FeeTier, SplitAllocation
from jezz.guards import BudgetExceededError

_INVALID_INPUT_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_allocation_conserves_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    allocation: SplitAllocation,
) -> None:
    expected_fee = (gross_cents * FEE_TIER_BPS[tier]) // 10_000
    expected_net = gross_cents - expected_fee
    assert allocation.fee_cents == expected_fee
    assert allocation.net_cents == expected_net
    assert len(allocation.shares_cents) == len(weights)
    assert allocation.fee_cents + sum(allocation.shares_cents) == gross_cents


def _assert_remainder_distribution(
    net_cents: int,
    weights: tuple[int, ...],
    shares_cents: tuple[int, ...],
) -> None:
    total_weight = sum(weights)
    base_shares = tuple((net_cents * w) // total_weight for w in weights)
    remainder = net_cents - sum(base_shares)
    assert 0 <= remainder < len(weights)
    expected_shares = tuple(
        base + (1 if idx < remainder else 0) for idx, base in enumerate(base_shares)
    )
    assert shares_cents == expected_shares


@given(
    gross_cents=st.integers(min_value=0, max_value=10_000_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=100_000), min_size=1, max_size=25).map(
        tuple
    ),
)
def test_payout_conserves_exact_integer_cents(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact integer fee deduction and full cent conservation across all tiers."""
    allocation = allocate_payout(gross_cents, tier, weights)
    _assert_allocation_conserves_cents(gross_cents, tier, weights, allocation)
    _assert_remainder_distribution(allocation.net_cents, weights, allocation.shares_cents)


@given(
    gross_cents=st.integers(min_value=0, max_value=1_000_000),
    tier=st.sampled_from(FeeTier),
    weights=st.lists(st.integers(min_value=1, max_value=1_000), min_size=2, max_size=12).map(
        tuple
    ),
)
def test_remainder_and_invalid_inputs(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify deterministic remainder allocation and rejection of invalid inputs."""
    allocation = allocate_payout(gross_cents, tier, weights)
    _assert_remainder_distribution(allocation.net_cents, weights, allocation.shares_cents)

    with pytest.raises(_INVALID_INPUT_ERRORS):
        allocate_payout(-1, tier, weights)

    with pytest.raises(_INVALID_INPUT_ERRORS):
        allocate_payout(gross_cents, tier, ())

    with pytest.raises(_INVALID_INPUT_ERRORS):
        allocate_payout(gross_cents, tier, (0, *weights))

    with pytest.raises(_INVALID_INPUT_ERRORS):
        allocate_payout(gross_cents, tier, (*weights, -5))
