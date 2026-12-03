"""Unit tests for bps_split fee deduction and pro-rata payout allocation."""

from typing import cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_standard_fee_deduction_and_even_split() -> None:
    """Verify standard retail fee deduction and even two-way split."""
    result = allocate_payout(100_000, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 350
    assert result.net_cents == 99_650
    assert result.shares_cents == (49_825, 49_825)
    assert result.fee_cents + sum(result.shares_cents) == 100_000


def test_pro_rata_split_with_remainder_distribution() -> None:
    """Verify deterministic +1 cent remainder distribution to leading indices."""
    result = allocate_payout(10_000, FeeTier.INTERNAL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 10_000
    assert result.shares_cents == (3_334, 3_333, 3_333)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_zero_gross_amount() -> None:
    """Verify zero gross amount produces zero fee, net, and shares."""
    result = allocate_payout(0, FeeTier.PLUS, (3, 7))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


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
def test_all_fee_tiers_apply_exact_basis_points(
    tier: FeeTier,
    expected_fee: int,
) -> None:
    """Verify each FeeTier applies its exact basis-point rate."""
    result = allocate_payout(10_000, tier, (1,))
    assert result.fee_cents == expected_fee
    assert result.net_cents == 10_000 - expected_fee
    assert result.shares_cents == (10_000 - expected_fee,)


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (1, FeeTier.RETAIL, (1, 2, 3)),
        (999, FeeTier.PLUS, (7, 13, 19)),
        (123_456_789, FeeTier.PRIME, (5, 10, 15, 20)),
        (50_001, FeeTier.SOVEREIGN, (2, 3, 5, 7, 11)),
        (7, FeeTier.INTERNAL, (1, 1, 1, 1, 1)),
    ],
)
def test_cent_conservation_invariants(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify strict cent conservation across varied amounts and weights."""
    result = allocate_payout(gross_cents, tier, weights)
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert all(share >= 0 for share in result.shares_cents)


def test_negative_gross_cents_rejected() -> None:
    """Verify negative gross_cents raises ValueError."""
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(-1, FeeTier.PRIME, (1, 2))


def test_empty_weights_rejected() -> None:
    """Verify empty weights tuple raises ValueError."""
    with pytest.raises(ValueError, match="empty"):
        allocate_payout(1_000, FeeTier.SOVEREIGN, ())


@pytest.mark.parametrize("bad_weights", [(2, 0, 1), (2, -1), (0,)])
def test_non_positive_weights_rejected(bad_weights: tuple[int, ...]) -> None:
    """Verify zero or negative weights raise ValueError."""
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(1_000, FeeTier.RETAIL, bad_weights)


def test_unsupported_tier_rejected() -> None:
    """Verify unknown fee tier value raises ValueError."""
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, cast(FeeTier, "unknown"), (1, 1))


def test_split_allocation_forbids_extra_fields() -> None:
    """Verify SplitAllocation rejects unexpected fields."""
    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(
            {
                "fee_cents": 10,
                "net_cents": 990,
                "shares_cents": (495, 495),
                "extra_field": 123,
            }
        )
