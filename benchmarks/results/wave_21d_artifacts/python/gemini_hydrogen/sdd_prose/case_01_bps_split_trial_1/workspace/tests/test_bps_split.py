from typing import cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_standard_fee_deduction_and_even_split() -> None:
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (4_983, 4_982)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_remainder_distribution() -> None:
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (34, 33, 33)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == 100


def test_zero_gross_amount() -> None:
    result = allocate_payout(0, FeeTier.PRIME, (2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == 0


@pytest.mark.parametrize(
    ("tier", "expected_fee"),
    [
        (FeeTier.RETAIL, 35),
        (FeeTier.PLUS, 20),
        (FeeTier.PRIME, 10),
        (FeeTier.SOVEREIGN, 3),
        (FeeTier.INTERNAL, 0),
    ],
)
def test_all_fee_tiers(tier: FeeTier, expected_fee: int) -> None:
    gross = 10_000
    result = allocate_payout(gross, tier, (1,))
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross - expected_fee
    assert result.shares_cents == (gross - expected_fee,)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross


def test_unequal_weights_conservation() -> None:
    gross = 1_234_567
    result = allocate_payout(gross, FeeTier.SOVEREIGN, (3, 5, 7, 11))
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross


def test_reject_negative_gross_cents() -> None:
    with pytest.raises(ValueError, match="gross_cents"):
        allocate_payout(-1, FeeTier.INTERNAL, (1,))


def test_reject_empty_weights() -> None:
    with pytest.raises(ValueError, match="weights"):
        allocate_payout(100, FeeTier.PLUS, ())


@pytest.mark.parametrize("bad_weights", [(2, 0), (2, -1), (0,), (-5,)])
def test_reject_non_positive_weights(bad_weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(100, FeeTier.SOVEREIGN, bad_weights)


def test_reject_invalid_tier() -> None:
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(100, cast(FeeTier, "invalid"), (1,))


def test_split_allocation_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        SplitAllocation(fee_cents=0, net_cents=100, shares_cents=(100,), extra_field=1)  # type: ignore[call-arg]
