"""Unit tests for bps_split contracts and exact-integer payout allocation."""

from typing import Any

import pytest
from pydantic import ValidationError

from bps_split import TIER_BPS, FeeTier, SplitAllocation, allocate_payout


def test_fee_tier_values_and_bps_mapping() -> None:
    """Verify all FeeTier members and their immutable TIER_BPS rates."""
    assert FeeTier.RETAIL == "retail"
    assert FeeTier.PLUS == "plus"
    assert FeeTier.PRIME == "prime"
    assert FeeTier.SOVEREIGN == "sovereign"
    assert FeeTier.INTERNAL == "internal"
    assert len(FeeTier) == 5

    assert TIER_BPS[FeeTier.RETAIL] == 35
    assert TIER_BPS[FeeTier.PLUS] == 20
    assert TIER_BPS[FeeTier.PRIME] == 10
    assert TIER_BPS[FeeTier.SOVEREIGN] == 3
    assert TIER_BPS[FeeTier.INTERNAL] == 0


def test_split_allocation_contract_immutability_and_extra_forbid() -> None:
    """Verify SplitAllocation is frozen and rejects unexpected fields."""
    alloc = SplitAllocation(fee_cents=35, net_cents=9_965, shares_cents=(4_983, 4_982))
    assert alloc.fee_cents == 35
    assert alloc.net_cents == 9_965
    assert alloc.shares_cents == (4_983, 4_982)

    with pytest.raises(ValidationError):
        alloc.fee_cents = 0  # type: ignore[misc]

    with pytest.raises(ValidationError):
        SplitAllocation(  # type: ignore[call-arg]
            fee_cents=0,
            net_cents=100,
            shares_cents=(100,),
            unexpected=1,
        )


def test_acceptance_standard_retail_even_split() -> None:
    """Scenario: Standard fee deduction and even split."""
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (4_983, 4_982)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_acceptance_internal_zero_fee_uneven_remainder() -> None:
    """Scenario: Zero-fee internal tier with uneven weighted remainder."""
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (34, 33, 33)
    assert result.fee_cents + sum(result.shares_cents) == 100


def test_acceptance_zero_gross_amount() -> None:
    """Scenario: Zero gross amount."""
    result = allocate_payout(0, FeeTier.PRIME, (2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)
    assert result.fee_cents + sum(result.shares_cents) == 0


@pytest.mark.parametrize("bad_gross", [-1, -100, True, False, 10.5, "100"])
def test_invalid_gross_cents_raises_value_error(bad_gross: Any) -> None:
    """Reject negative, boolean, or non-integer gross_cents."""
    with pytest.raises(ValueError, match="gross_cents"):
        allocate_payout(bad_gross, FeeTier.PLUS, (1,))


def test_empty_weights_raises_value_error() -> None:
    """Reject empty weights tuple."""
    with pytest.raises(ValueError, match="weights"):
        allocate_payout(1_000, FeeTier.SOVEREIGN, ())


@pytest.mark.parametrize(
    "bad_weights",
    [
        (0,),
        (2, 0, 1),
        (2, -1),
        (True, 1),
        (1, False),
        (1, 2.5),
    ],
)
def test_invalid_weights_raises_value_error(bad_weights: Any) -> None:
    """Reject zero, negative, boolean, or non-integer weights."""
    with pytest.raises(ValueError, match="weights"):
        allocate_payout(1_000, FeeTier.RETAIL, bad_weights)


@pytest.mark.parametrize("bad_tier", ["retail", "unknown", 35, None])
def test_unsupported_tier_raises_value_error(bad_tier: Any) -> None:
    """Reject unsupported or non-FeeTier tier values."""
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, bad_tier, (1, 1))


def test_edge_cases_and_conservation_invariants() -> None:
    """Verify single recipient, asymmetric weights, max remainder, all tiers, and large gross."""
    single = allocate_payout(999, FeeTier.PLUS, (1,))
    assert single.fee_cents == 1
    assert single.net_cents == 998
    assert single.shares_cents == (998,)

    asymmetric = allocate_payout(10_000, FeeTier.SOVEREIGN, (1, 2, 7))
    assert asymmetric.fee_cents == 3
    assert asymmetric.net_cents == 9_997
    assert asymmetric.shares_cents == (1_000, 2_000, 6_997)
    assert sum(asymmetric.shares_cents) == asymmetric.net_cents
    assert asymmetric.fee_cents + sum(asymmetric.shares_cents) == 10_000

    max_rem = allocate_payout(7, FeeTier.INTERNAL, (1, 1, 1, 1))
    assert max_rem.shares_cents == (2, 2, 2, 1)
    assert sum(max_rem.shares_cents) == 7

    large_gross = 10**12
    for tier in FeeTier:
        alloc = allocate_payout(large_gross, tier, (3, 5, 7, 11))
        assert sum(alloc.shares_cents) == alloc.net_cents
        assert alloc.fee_cents + sum(alloc.shares_cents) == large_gross
        assert alloc.fee_cents == (large_gross * TIER_BPS[tier]) // 10_000
