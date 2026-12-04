"""Unit tests for bps_split fee calculation and pro-rata payout allocation."""

from typing import Any, cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_standard_retail_even_split() -> None:
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (4_983, 4_982)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_remainder_distribution_equal_weights() -> None:
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (34, 33, 33)
    assert sum(result.shares_cents) == 100


def test_zero_gross_cents_boundary() -> None:
    result = allocate_payout(0, FeeTier.PLUS, (2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


@pytest.mark.parametrize(
    ("tier", "expected_fee"),
    [
        (FeeTier.RETAIL, 350),
        (FeeTier.PLUS, 200),
        (FeeTier.PRIME, 100),
        (FeeTier.SOVEREIGN, 30),
        (FeeTier.INTERNAL, 0),
    ],
)
def test_all_fee_tier_rates(tier: FeeTier, expected_fee: int) -> None:
    gross_cents = 100_000
    result = allocate_payout(gross_cents, tier, (1,))
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert result.shares_cents == (gross_cents - expected_fee,)


def test_reject_negative_gross_cents() -> None:
    with pytest.raises(ValueError, match="gross_cents must be non-negative"):
        allocate_payout(-1, FeeTier.PRIME, (1, 2))


def test_reject_empty_weights() -> None:
    with pytest.raises(ValueError, match="weights must not be empty"):
        allocate_payout(1_000, FeeTier.SOVEREIGN, ())


@pytest.mark.parametrize("bad_weights", [(5, 0), (5, -2), (0,), (-1, -3)])
def test_reject_non_positive_weights(bad_weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="all weights must be positive"):
        allocate_payout(1_000, FeeTier.RETAIL, bad_weights)


def test_reject_unsupported_tier() -> None:
    bad_tier = cast(FeeTier, cast(Any, "unknown"))
    with pytest.raises(ValueError, match="unsupported fee tier"):
        allocate_payout(1_000, bad_tier, (1,))


def test_split_allocation_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(
            {
                "fee_cents": 0,
                "net_cents": 100,
                "shares_cents": (50, 50),
                "extra_field": 1,
            }
        )


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (1, FeeTier.RETAIL, (1, 1, 1)),
        (999, FeeTier.PLUS, (3, 5, 7)),
        (12_345, FeeTier.PRIME, (10, 20, 30, 40)),
        (1_000_001, FeeTier.SOVEREIGN, (7, 11, 13, 17)),
        (50_003, FeeTier.INTERNAL, (2, 3, 5, 8, 13)),
    ],
)
def test_strict_cent_conservation(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
