from typing import Any, cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout
from bps_split.contracts import TIER_BPS


def test_fee_tier_values_and_bps_lookup() -> None:
    """Verify all FeeTier StrEnum values and TIER_BPS basis-point mappings."""
    expected = {
        FeeTier.RETAIL: ("retail", 35),
        FeeTier.PLUS: ("plus", 20),
        FeeTier.PRIME: ("prime", 10),
        FeeTier.SOVEREIGN: ("sovereign", 3),
        FeeTier.INTERNAL: ("internal", 0),
    }
    assert set(FeeTier) == set(expected)
    for tier, (value, bps) in expected.items():
        assert tier.value == value
        assert TIER_BPS[tier] == bps


def test_retail_uneven_pro_rata_split() -> None:
    """Verify standard RETAIL fee and uneven pro-rata split acceptance scenario."""
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (3322, 3322, 3321)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_internal_zero_fee_tier() -> None:
    """Verify INTERNAL zero-fee tier preserves full gross amount."""
    result = allocate_payout(1_000, FeeTier.INTERNAL, (3, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 1_000
    assert result.shares_cents == (750, 250)


@pytest.mark.parametrize(
    ("tier", "expected_fee"),
    [
        (FeeTier.PLUS, 1),
        (FeeTier.PRIME, 0),
        (FeeTier.SOVEREIGN, 0),
    ],
)
def test_sub_10000_floor_division(tier: FeeTier, expected_fee: int) -> None:
    """Verify floor division on sub-10000 gross amount for PLUS, PRIME, and SOVEREIGN."""
    gross_cents = 999
    result = allocate_payout(gross_cents, tier, (2, 3))
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


def test_zero_gross_amount() -> None:
    """Verify zero gross amount yields zero fee, net, and shares."""
    result = allocate_payout(0, FeeTier.RETAIL, (1, 2))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


def test_single_recipient_conservation() -> None:
    """Verify single recipient receives entire net_cents with no remainder."""
    result = allocate_payout(12_345, FeeTier.PLUS, (5,))
    assert result.fee_cents == 24
    assert result.net_cents == 12_321
    assert result.shares_cents == (12_321,)
    assert result.fee_cents + sum(result.shares_cents) == 12_345


def test_maximum_remainder_distribution() -> None:
    """Verify remainder equal to len(weights) - 1 gives +1 cent to all but last."""
    result = allocate_payout(2, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 2
    assert result.shares_cents == (1, 1, 0)
    assert sum(result.shares_cents) == result.net_cents


def test_large_gross_amount_conservation() -> None:
    """Verify exact integer conservation for large cent amounts."""
    gross_cents = 10**12
    weights = (7, 13, 19, 23)
    result = allocate_payout(gross_cents, FeeTier.SOVEREIGN, weights)
    assert result.fee_cents == 3 * 10**8
    assert result.net_cents == gross_cents - result.fee_cents
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


@pytest.mark.parametrize(
    ("gross_cents", "weights"),
    [
        (-1, (1,)),
        (100, ()),
        (100, (2, 0)),
        (100, (2, -1)),
    ],
)
def test_invalid_values_raise_value_error(
    gross_cents: int,
    weights: tuple[int, ...],
) -> None:
    """Verify negative gross_cents, empty weights, and non-positive weights raise ValueError."""
    with pytest.raises(ValueError):
        allocate_payout(gross_cents, FeeTier.PRIME, weights)


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (True, FeeTier.RETAIL, (1,)),
        (10.5, FeeTier.RETAIL, (1,)),
        (100, FeeTier.RETAIL, (True, 1)),
        (100, FeeTier.RETAIL, (1.5, 1)),
        (100, "unknown", (1,)),
    ],
)
def test_invalid_types_and_tier_raise_value_error(
    gross_cents: Any,
    tier: Any,
    weights: Any,
) -> None:
    """Verify booleans, non-integers, and unsupported tiers raise ValueError."""
    with pytest.raises(ValueError):
        allocate_payout(
            cast(int, gross_cents),
            cast(FeeTier, tier),
            cast(tuple[int, ...], weights),
        )


def test_split_allocation_rejects_extra_fields() -> None:
    """Verify SplitAllocation forbids unexpected extra fields."""
    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(
            {
                "fee_cents": 10,
                "net_cents": 90,
                "shares_cents": (45, 45),
                "unexpected": 1,
            }
        )
