from typing import cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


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
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_fee_truncation_floor_integer_division() -> None:
    result = allocate_payout(999, FeeTier.SOVEREIGN, (2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 999
    assert result.shares_cents == (400, 599)
    assert result.fee_cents + sum(result.shares_cents) == 999


def test_standard_retail_even_split() -> None:
    result = allocate_payout(100_000, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 350
    assert result.net_cents == 99_650
    assert result.shares_cents == (49_825, 49_825)
    assert result.fee_cents + sum(result.shares_cents) == 100_000


def test_single_remainder_cent_to_lowest_index() -> None:
    result = allocate_payout(10_000, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 10_000
    assert result.shares_cents == (3_334, 3_333, 3_333)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_multiple_remainder_cents_to_earliest_indices() -> None:
    result = allocate_payout(10, FeeTier.INTERNAL, (1, 1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 10
    assert result.shares_cents == (3, 3, 2, 2)
    assert result.fee_cents + sum(result.shares_cents) == 10


def test_zero_gross_amount() -> None:
    result = allocate_payout(0, FeeTier.PLUS, (5, 10, 15))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0, 0)


def test_large_integer_precision() -> None:
    gross = 10**18 + 7
    result = allocate_payout(gross, FeeTier.PRIME, (3, 7, 11))
    assert result.fee_cents == (gross * 10) // 10_000
    assert result.net_cents == gross - result.fee_cents
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross


@pytest.mark.parametrize("gross_cents", [-1, -10_000])
def test_reject_negative_gross(gross_cents: int) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(gross_cents, FeeTier.RETAIL, (1,))


def test_reject_empty_weights() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        allocate_payout(100, FeeTier.PRIME, ())


@pytest.mark.parametrize("weights", [(2, 0, 3), (2, -1), (0,), (-5,)])
def test_reject_non_positive_weights(weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(100, FeeTier.PRIME, weights)


def test_reject_unsupported_fee_tier() -> None:
    bad_tier = cast(FeeTier, "platinum")
    with pytest.raises(ValueError, match="unsupported fee tier"):
        allocate_payout(100, bad_tier, (1,))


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


def test_split_allocation_is_frozen() -> None:
    allocation = allocate_payout(100, FeeTier.INTERNAL, (1,))
    with pytest.raises(ValidationError):
        allocation.fee_cents = 5  # type: ignore[misc]


@pytest.mark.parametrize("gross_cents", [0, 1, 17, 999, 10_000, 123_456_789])
@pytest.mark.parametrize("tier", list(FeeTier))
@pytest.mark.parametrize("weights", [(1,), (1, 2), (3, 5, 8), (1, 1, 1, 1, 1)])
def test_conservation_invariants_matrix(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert result.fee_cents >= 0
    assert result.net_cents >= 0
    assert all(share >= 0 for share in result.shares_cents)
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
