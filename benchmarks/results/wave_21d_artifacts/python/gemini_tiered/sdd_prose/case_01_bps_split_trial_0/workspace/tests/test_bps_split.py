from typing import Any, cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_fee_tier_members_and_values() -> None:
    assert list(FeeTier) == [
        FeeTier.RETAIL,
        FeeTier.PLUS,
        FeeTier.PRIME,
        FeeTier.SOVEREIGN,
        FeeTier.INTERNAL,
    ]
    assert FeeTier.RETAIL == "retail"
    assert FeeTier.PLUS == "plus"
    assert FeeTier.PRIME == "prime"
    assert FeeTier.SOVEREIGN == "sovereign"
    assert FeeTier.INTERNAL == "internal"


def test_split_allocation_contract_and_immutability() -> None:
    allocation = SplitAllocation(
        fee_cents=350,
        net_cents=99_650,
        shares_cents=(49_825, 49_825),
    )
    assert allocation.fee_cents == 350
    assert allocation.net_cents == 99_650
    assert allocation.shares_cents == (49_825, 49_825)
    with pytest.raises(ValidationError):
        cast(Any, allocation).fee_cents = 0


def test_split_allocation_rejects_extra_fields() -> None:
    payload: dict[str, Any] = {
        "fee_cents": 0,
        "net_cents": 10,
        "shares_cents": [10],
        "extra_field": 1,
    }
    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(payload)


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
def test_all_fee_tiers_floor_division(tier: FeeTier, expected_fee: int) -> None:
    gross_cents = 123_456
    weights = (2, 3, 5)
    result = allocate_payout(gross_cents, tier, weights)

    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == result.net_cents


def test_even_pro_rata_split() -> None:
    result = allocate_payout(100_000, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 350
    assert result.net_cents == 99_650
    assert result.shares_cents == (49_825, 49_825)
    assert result.fee_cents + sum(result.shares_cents) == 100_000


def test_single_cent_remainder_distribution() -> None:
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (34, 33, 33)
    assert result.fee_cents + sum(result.shares_cents) == 100


def test_multi_cent_remainder_distribution() -> None:
    result = allocate_payout(101, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 101
    assert result.shares_cents == (34, 34, 33)
    assert result.fee_cents + sum(result.shares_cents) == 101


def test_asymmetric_weighted_remainder() -> None:
    # 10 cents split by (2, 3, 2) -> total_weight=7: base=(2, 4, 2), rem=2 -> (3, 5, 2)
    result = allocate_payout(10, FeeTier.INTERNAL, (2, 3, 2))
    assert result.fee_cents == 0
    assert result.net_cents == 10
    assert result.shares_cents == (3, 5, 2)


def test_zero_gross_payout() -> None:
    result = allocate_payout(0, FeeTier.RETAIL, (3, 7))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


def test_single_recipient_payout() -> None:
    result = allocate_payout(9_999, FeeTier.PRIME, (1,))
    assert result.fee_cents == 9
    assert result.net_cents == 9_990
    assert result.shares_cents == (9_990,)


def test_large_arbitrary_precision_payout() -> None:
    gross_cents = 10**18 + 7
    weights = (1, 2, 3, 5)
    result = allocate_payout(gross_cents, FeeTier.SOVEREIGN, weights)

    expected_fee = (gross_cents * 3) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (1, FeeTier.RETAIL, (1, 1, 1)),
        (999, FeeTier.PLUS, (7, 11, 13)),
        (50_005, FeeTier.PRIME, (1, 2, 3, 4)),
        (1_000_003, FeeTier.SOVEREIGN, (10, 20, 30, 40)),
        (42, FeeTier.INTERNAL, (5, 3, 2, 1)),
    ],
)
def test_conservation_invariants(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + result.net_cents == gross_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert len(result.shares_cents) == len(weights)


def test_reject_negative_gross_cents() -> None:
    with pytest.raises(ValueError, match="gross_cents"):
        allocate_payout(-1, FeeTier.PRIME, (1,))


def test_reject_boolean_gross_cents() -> None:
    with pytest.raises(ValueError, match="gross_cents"):
        allocate_payout(cast(int, True), FeeTier.PRIME, (1,))


def test_reject_empty_weights() -> None:
    with pytest.raises(ValueError, match="weights"):
        allocate_payout(1_000, FeeTier.PLUS, ())


@pytest.mark.parametrize(
    "bad_weights",
    [
        (2, 0, 3),
        (2, -1),
        (0,),
        (1, cast(int, True)),
    ],
)
def test_reject_non_positive_or_bool_weights(bad_weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="weights"):
        allocate_payout(1_000, FeeTier.SOVEREIGN, bad_weights)


def test_reject_unsupported_tier() -> None:
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, cast(FeeTier, "gold"), (1,))
