"""Unit tests for bps_split payout fee and pro-rata allocation."""

from typing import Any

import pytest
from pydantic import ValidationError

from bps_split import TIER_BPS, FeeTier, SplitAllocation, allocate_payout


def test_retail_tier_remainder_distribution() -> None:
    result = allocate_payout(100_000, FeeTier.RETAIL, (1, 1, 1))
    assert result.fee_cents == 350
    assert result.net_cents == 99_650
    assert result.shares_cents == (33_217, 33_217, 33_216)
    assert result.fee_cents + sum(result.shares_cents) == 100_000


def test_sovereign_tier_unequal_weights() -> None:
    result = allocate_payout(10_001, FeeTier.SOVEREIGN, (2, 3, 5))
    assert result.fee_cents == 3
    assert result.net_cents == 9_998
    assert result.shares_cents == (2_000, 2_999, 4_999)
    assert result.fee_cents + sum(result.shares_cents) == 10_001


def test_internal_tier_zero_bps() -> None:
    result = allocate_payout(500, FeeTier.INTERNAL, (1, 2))
    assert result.fee_cents == 0
    assert result.net_cents == 500
    assert result.shares_cents == (167, 333)
    assert result.fee_cents + sum(result.shares_cents) == 500


@pytest.mark.parametrize(
    ("tier", "expected_fee", "expected_net"),
    [
        (FeeTier.RETAIL, 35, 9_965),
        (FeeTier.PLUS, 20, 9_980),
        (FeeTier.PRIME, 10, 9_990),
        (FeeTier.SOVEREIGN, 3, 9_997),
        (FeeTier.INTERNAL, 0, 10_000),
    ],
)
def test_all_fee_tiers_exact_rates(
    tier: FeeTier,
    expected_fee: int,
    expected_net: int,
) -> None:
    result = allocate_payout(10_000, tier, (1,))
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert result.shares_cents == (expected_net,)
    assert TIER_BPS[tier] == expected_fee


def test_zero_gross_payout() -> None:
    result = allocate_payout(0, FeeTier.PLUS, (1, 4))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


@pytest.mark.parametrize("gross_cents", [0, 1, 7, 999, 10_000_000_003])
@pytest.mark.parametrize(
    "weights",
    [
        (1,),
        (1, 1, 1),
        (2, 3, 5),
        (10, 20, 30, 40),
        (7, 11, 13, 17, 19),
    ],
)
@pytest.mark.parametrize("tier", list(FeeTier))
def test_conservation_and_remainder_invariants(
    gross_cents: int,
    weights: tuple[int, ...],
    tier: FeeTier,
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == result.net_cents
    assert len(result.shares_cents) == len(weights)
    assert all(share >= 0 for share in result.shares_cents)


def test_negative_gross_rejected() -> None:
    with pytest.raises(ValueError, match="gross_cents must be non-negative"):
        allocate_payout(-1, FeeTier.RETAIL, (1,))


def test_empty_weights_rejected() -> None:
    with pytest.raises(ValueError, match="weights must not be empty"):
        allocate_payout(1_000, FeeTier.PRIME, ())


@pytest.mark.parametrize("weights", [(1, 0), (2, -3)])
def test_non_positive_weights_rejected(weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="All weights must be positive integers"):
        allocate_payout(1_000, FeeTier.PRIME, weights)


def test_unsupported_tier_rejected() -> None:
    unsupported_tier: Any = "enterprise"
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, unsupported_tier, (1,))


def test_split_allocation_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        SplitAllocation(
            fee_cents=0,
            net_cents=100,
            shares_cents=(100,),
            extra_field=1,  # type: ignore[call-arg]
        )


def test_split_allocation_is_frozen() -> None:
    allocation = SplitAllocation(fee_cents=0, net_cents=100, shares_cents=(100,))
    with pytest.raises(ValidationError):
        allocation.fee_cents = 5  # type: ignore[misc]
