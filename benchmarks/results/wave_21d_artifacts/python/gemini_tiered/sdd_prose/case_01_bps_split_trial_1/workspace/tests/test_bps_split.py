"""Unit tests for the bps_split package."""

from typing import cast

import pytest
from pydantic import ValidationError

from bps_split import TIER_BPS, FeeTier, SplitAllocation, allocate_payout


def test_fee_tier_members_and_rates() -> None:
    """Verify FeeTier members, string values, and TIER_BPS lookup rates."""
    assert FeeTier.RETAIL == "retail"
    assert FeeTier.PLUS == "plus"
    assert FeeTier.PRIME == "prime"
    assert FeeTier.SOVEREIGN == "sovereign"
    assert FeeTier.INTERNAL == "internal"

    assert TIER_BPS[FeeTier.RETAIL] == 35
    assert TIER_BPS[FeeTier.PLUS] == 20
    assert TIER_BPS[FeeTier.PRIME] == 10
    assert TIER_BPS[FeeTier.SOVEREIGN] == 3
    assert TIER_BPS[FeeTier.INTERNAL] == 0
    assert len(TIER_BPS) == 5

    with pytest.raises(TypeError):
        TIER_BPS[FeeTier.RETAIL] = 99  # type: ignore[index]


def test_split_allocation_serialization_and_extra_forbid() -> None:
    """Verify SplitAllocation JSON round-trip and rejection of unexpected fields."""
    alloc = SplitAllocation(fee_cents=35, net_cents=9_965, shares_cents=(4_983, 4_982))
    raw_json = alloc.model_dump_json()
    restored = SplitAllocation.model_validate_json(raw_json)
    assert restored == alloc

    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(
            {
                "fee_cents": 0,
                "net_cents": 100,
                "shares_cents": (100,),
                "unexpected": 1,
            }
        )


def test_retail_even_split() -> None:
    """Retail tier fee deduction and even pro-rata split."""
    result = allocate_payout(100_000, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 350
    assert result.net_cents == 99_650
    assert result.shares_cents == (49_825, 49_825)
    assert result.fee_cents + sum(result.shares_cents) == 100_000


def test_remainder_distribution_one_cent() -> None:
    """Single remainder cent goes to index 0."""
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (34, 33, 33)
    assert result.fee_cents + sum(result.shares_cents) == 100


def test_remainder_distribution_two_cents() -> None:
    """Multiple remainder cents go to indices 0 .. rem - 1."""
    result = allocate_payout(101, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 101
    assert result.shares_cents == (34, 34, 33)
    assert result.fee_cents + sum(result.shares_cents) == 101


def test_plus_unequal_weights() -> None:
    """Unequal weights with PLUS fee tier."""
    result = allocate_payout(10_000, FeeTier.PLUS, (1, 2, 3))
    assert result.fee_cents == 20
    assert result.net_cents == 9_980
    assert result.shares_cents == (1_664, 3_326, 4_990)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_sovereign_floor_division_fee() -> None:
    """Fractional bps fee floors to 0 cents."""
    result = allocate_payout(1_000, FeeTier.SOVEREIGN, (1,))
    assert result.fee_cents == 0
    assert result.net_cents == 1_000
    assert result.shares_cents == (1_000,)


def test_prime_multi_recipient_split() -> None:
    """PRIME tier 10 bps fee deduction and weighted split."""
    result = allocate_payout(50_000, FeeTier.PRIME, (2, 3, 5))
    assert result.fee_cents == 50
    assert result.net_cents == 49_950
    assert result.shares_cents == (9_990, 14_985, 24_975)
    assert result.fee_cents + sum(result.shares_cents) == 50_000


def test_zero_gross_payout() -> None:
    """Zero gross amount yields zero fee, net, and shares."""
    result = allocate_payout(0, FeeTier.PRIME, (2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


@pytest.mark.parametrize("tier", list(FeeTier))
def test_single_recipient_all_tiers(tier: FeeTier) -> None:
    """Single recipient receives full net_cents across all tiers."""
    gross = 123_456
    result = allocate_payout(gross, tier, (7,))
    expected_fee = (gross * TIER_BPS[tier]) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross - expected_fee
    assert result.shares_cents == (result.net_cents,)
    assert result.fee_cents + sum(result.shares_cents) == gross


def test_large_integer_conservation() -> None:
    """Arbitrary-precision integer arithmetic avoids float precision loss."""
    gross = 10**18 + 7
    weights = (3, 7, 11, 13)
    result = allocate_payout(gross, FeeTier.SOVEREIGN, weights)
    assert result.fee_cents + result.net_cents == gross
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross
    assert len(result.shares_cents) == len(weights)


@pytest.mark.parametrize("gross", [0, 1, 99, 1_000, 999_999])
@pytest.mark.parametrize("tier", list(FeeTier))
@pytest.mark.parametrize("weights", [(1,), (1, 1), (1, 2, 3), (5, 3, 2, 7, 11)])
def test_conservation_invariants(
    gross: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Strict conservation of cents and share count across combinations."""
    result = allocate_payout(gross, tier, weights)
    assert result.fee_cents >= 0
    assert result.net_cents >= 0
    assert result.fee_cents + result.net_cents == gross
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross
    assert len(result.shares_cents) == len(weights)
    assert all(share >= 0 for share in result.shares_cents)


def test_reject_negative_gross() -> None:
    """Negative gross_cents raises ValueError."""
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(-1, FeeTier.RETAIL, (1,))


def test_reject_empty_weights() -> None:
    """Empty weights tuple raises ValueError."""
    with pytest.raises(ValueError, match="at least one"):
        allocate_payout(1_000, FeeTier.RETAIL, ())


@pytest.mark.parametrize("bad_weights", [(2, 0, 1), (2, -5, 1), (0,)])
def test_reject_non_positive_weights(bad_weights: tuple[int, ...]) -> None:
    """Any zero or negative weight raises ValueError."""
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(1_000, FeeTier.RETAIL, bad_weights)


def test_reject_unsupported_tier() -> None:
    """Unsupported fee tier raises ValueError."""
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, cast(FeeTier, "invalid"), (1,))
