from typing import Any, cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_retail_tier_remainder_distribution() -> None:
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (3_322, 3_322, 3_321)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


@pytest.mark.parametrize(
    ("tier", "expected_fee"),
    [
        (FeeTier.RETAIL, 432),
        (FeeTier.PLUS, 246),
        (FeeTier.PRIME, 123),
        (FeeTier.SOVEREIGN, 37),
        (FeeTier.INTERNAL, 0),
    ],
)
def test_all_fee_tiers_exact_floor_division(tier: FeeTier, expected_fee: int) -> None:
    gross_cents = 123_456
    result = allocate_payout(gross_cents, tier, (1,))
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert result.shares_cents == (result.net_cents,)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


def test_unequal_weights_leading_remainder() -> None:
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 2, 4))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (15, 28, 57)
    assert sum(result.shares_cents) == 100


def test_zero_gross_payout() -> None:
    result = allocate_payout(0, FeeTier.PLUS, (3, 7))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)
    assert result.fee_cents + sum(result.shares_cents) == 0


def test_large_payout_exact_conservation() -> None:
    gross_cents = 10**18 + 7
    result = allocate_payout(gross_cents, FeeTier.SOVEREIGN, (1, 2, 3, 4, 5))
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == result.net_cents
    assert len(result.shares_cents) == 5


@pytest.mark.parametrize("bad_gross", [-1, -100, True, False])
def test_reject_invalid_gross_cents(bad_gross: Any) -> None:
    with pytest.raises(ValueError, match="gross_cents"):
        allocate_payout(cast(int, bad_gross), FeeTier.PRIME, (1,))


def test_reject_empty_weights() -> None:
    with pytest.raises(ValueError, match="weights must not be empty"):
        allocate_payout(1_000, FeeTier.SOVEREIGN, ())


@pytest.mark.parametrize(
    "bad_weights",
    [
        (2, 0, 3),
        (2, -1, 3),
        (True, 2),
        (1, False),
    ],
)
def test_reject_invalid_weights(bad_weights: tuple[Any, ...]) -> None:
    with pytest.raises(ValueError, match="All weights must be positive integers"):
        allocate_payout(1_000, FeeTier.RETAIL, cast(tuple[int, ...], bad_weights))


def test_reject_invalid_tier() -> None:
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, cast(FeeTier, "platinum"), (1,))


def test_split_allocation_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(
            {
                "fee_cents": 0,
                "net_cents": 10,
                "shares_cents": (10,),
                "unexpected": 1,
            }
        )
