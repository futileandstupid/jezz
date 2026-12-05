"""Unit tests for bps_split payout fee and pro-rata allocation."""

from typing import cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_standard_retail_payout_with_remainder() -> None:
    result = allocate_payout(gross_cents=10_000, tier=FeeTier.RETAIL, weights=(1, 1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (3322, 3322, 3321)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_zero_gross_payout() -> None:
    result = allocate_payout(gross_cents=0, tier=FeeTier.PRIME, weights=(2, 3))
    assert result == SplitAllocation(fee_cents=0, net_cents=0, shares_cents=(0, 0))


def test_internal_zero_fee_tier() -> None:
    result = allocate_payout(gross_cents=1_005, tier=FeeTier.INTERNAL, weights=(1, 2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 1_005
    assert sum(result.shares_cents) == 1_005
    assert result.shares_cents == (168, 335, 502)


@pytest.mark.parametrize(
    ("tier", "expected_fee_cents"),
    [
        (FeeTier.RETAIL, 35),
        (FeeTier.PLUS, 20),
        (FeeTier.PRIME, 10),
        (FeeTier.SOVEREIGN, 3),
        (FeeTier.INTERNAL, 0),
    ],
)
def test_all_fee_tiers_map_to_expected_bps(tier: FeeTier, expected_fee_cents: int) -> None:
    result = allocate_payout(gross_cents=10_000, tier=tier, weights=(1,))
    assert result.fee_cents == expected_fee_cents
    assert result.net_cents == 10_000 - expected_fee_cents
    assert result.shares_cents == (result.net_cents,)


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (1, FeeTier.RETAIL, (1, 1, 1)),
        (99, FeeTier.PLUS, (7, 13, 29)),
        (12_345, FeeTier.PRIME, (3, 5, 8, 13)),
        (999_999, FeeTier.SOVEREIGN, (1, 2, 3, 4, 5)),
        (50_001, FeeTier.INTERNAL, (11, 17, 23)),
    ],
)
def test_strict_cent_conservation_across_uneven_weights(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents=gross_cents, tier=tier, weights=weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (-1, FeeTier.RETAIL, (1,)),
        (100, FeeTier.PLUS, ()),
        (100, FeeTier.SOVEREIGN, (2, 0, 1)),
        (100, FeeTier.SOVEREIGN, (2, -1, 1)),
        (100, cast(FeeTier, "unknown"), (1,)),
    ],
)
def test_invalid_inputs_raise_value_error(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    with pytest.raises(ValueError):
        allocate_payout(gross_cents=gross_cents, tier=tier, weights=weights)


def test_split_allocation_immutability_and_extra_forbid() -> None:
    allocation = SplitAllocation(fee_cents=10, net_cents=90, shares_cents=(45, 45))
    with pytest.raises(ValidationError):
        setattr(allocation, "fee_cents", 20)

    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(
            {
                "fee_cents": 10,
                "net_cents": 90,
                "shares_cents": (45, 45),
                "unexpected": 1,
            }
        )
