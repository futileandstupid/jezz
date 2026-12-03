from typing import Any

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout
from bps_split.allocator import TIER_BPS


def test_fee_tier_values_and_bps_mapping() -> None:
    assert FeeTier.RETAIL.value == "retail"
    assert FeeTier.PLUS.value == "plus"
    assert FeeTier.PRIME.value == "prime"
    assert FeeTier.SOVEREIGN.value == "sovereign"
    assert FeeTier.INTERNAL.value == "internal"

    assert TIER_BPS[FeeTier.RETAIL] == 35
    assert TIER_BPS[FeeTier.PLUS] == 20
    assert TIER_BPS[FeeTier.PRIME] == 10
    assert TIER_BPS[FeeTier.SOVEREIGN] == 3
    assert TIER_BPS[FeeTier.INTERNAL] == 0


def test_split_allocation_immutable_and_forbids_extra() -> None:
    allocation = SplitAllocation(fee_cents=10, net_cents=90, shares_cents=(45, 45))
    with pytest.raises(ValidationError):
        allocation.fee_cents = 20  # type: ignore[misc]

    with pytest.raises(ValidationError):
        SplitAllocation(  # type: ignore[call-arg]
            fee_cents=10,
            net_cents=90,
            shares_cents=(45, 45),
            unexpected="bad",
        )


def test_retail_tier_fee_and_remainder_distribution() -> None:
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))
    assert result == SplitAllocation(
        fee_cents=35,
        net_cents=9_965,
        shares_cents=(3322, 3322, 3321),
    )
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_internal_tier_zero_fee_exact_weighted_split() -> None:
    result = allocate_payout(1_000, FeeTier.INTERNAL, (3, 7))
    assert result == SplitAllocation(
        fee_cents=0,
        net_cents=1_000,
        shares_cents=(300, 700),
    )


def test_sovereign_sub_bps_fee_floors_to_zero() -> None:
    result = allocate_payout(100, FeeTier.SOVEREIGN, (1,))
    assert result == SplitAllocation(
        fee_cents=0,
        net_cents=100,
        shares_cents=(100,),
    )


def test_zero_gross_boundary() -> None:
    result = allocate_payout(0, FeeTier.PRIME, (2, 3))
    assert result == SplitAllocation(
        fee_cents=0,
        net_cents=0,
        shares_cents=(0, 0),
    )


def test_invalid_inputs_raise_value_error_cases() -> None:
    with pytest.raises(ValueError):
        allocate_payout(-1, FeeTier.PLUS, (1, 2))
    with pytest.raises(ValueError):
        allocate_payout(1_000, FeeTier.RETAIL, ())
    with pytest.raises(ValueError):
        allocate_payout(1_000, FeeTier.RETAIL, (2, 0))
    with pytest.raises(ValueError):
        allocate_payout(1_000, FeeTier.RETAIL, (2, -1))


def test_unsupported_tier_raises_value_error() -> None:
    bad_tier: Any = "nonexistent"
    with pytest.raises(ValueError, match="unsupported fee tier"):
        allocate_payout(1_000, bad_tier, (1, 1))


@pytest.mark.parametrize("tier", list(FeeTier))
@pytest.mark.parametrize("gross_cents", [0, 1, 97, 10_007, 999_999_937])
@pytest.mark.parametrize("weights", [(1,), (1, 1, 1), (3, 5, 7, 11), (100, 1, 1)])
def test_conservation_invariant_sweep(
    tier: FeeTier,
    gross_cents: int,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == result.net_cents
    assert len(result.shares_cents) == len(weights)
    assert all(isinstance(s, int) for s in result.shares_cents)
