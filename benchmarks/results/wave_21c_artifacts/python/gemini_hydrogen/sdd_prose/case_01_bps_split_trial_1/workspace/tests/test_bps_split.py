from typing import cast

import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout
from bps_split.allocator import FEE_TIER_BPS


@pytest.mark.parametrize(
    ("tier", "expected_bps"),
    [
        (FeeTier.RETAIL, 35),
        (FeeTier.PLUS, 20),
        (FeeTier.PRIME, 10),
        (FeeTier.SOVEREIGN, 3),
        (FeeTier.INTERNAL, 0),
    ],
)
def test_fee_tier_bps_mapping(tier: FeeTier, expected_bps: int) -> None:
    """Verify each FeeTier maps to its exact basis-point rate."""
    assert FEE_TIER_BPS[tier] == expected_bps
    result = allocate_payout(10_000, tier, (1,))
    assert result.fee_cents == expected_bps
    assert result.net_cents == 10_000 - expected_bps
    assert result.shares_cents == (10_000 - expected_bps,)


def test_split_allocation_rejects_extra_fields() -> None:
    """Verify SplitAllocation forbids unexpected fields."""
    with pytest.raises(ValidationError):
        SplitAllocation(fee_cents=10, net_cents=90, shares_cents=(90,), extra_field=1)  # type: ignore[call-arg]


def test_acceptance_retail_equal_weights_with_remainder() -> None:
    """Verify exact fee and deterministic remainder distribution for RETAIL tier."""
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (3_322, 3_322, 3_321)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_acceptance_internal_zero_fee_weighted_split() -> None:
    """Verify zero-fee INTERNAL tier and weighted pro-rata split."""
    result = allocate_payout(1_000, FeeTier.INTERNAL, (2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 1_000
    assert result.shares_cents == (400, 600)
    assert result.fee_cents + sum(result.shares_cents) == 1_000


def test_acceptance_zero_gross_cents_boundary() -> None:
    """Verify zero gross_cents produces zero fee, net, and shares."""
    result = allocate_payout(0, FeeTier.PRIME, (1, 2))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (1, FeeTier.RETAIL, (1, 1, 1)),
        (99, FeeTier.PLUS, (3, 5, 7)),
        (12_345, FeeTier.PRIME, (1, 2, 3, 4)),
        (999_999, FeeTier.SOVEREIGN, (11, 13, 17, 19)),
        (1_000_001, FeeTier.INTERNAL, (100, 200, 300, 400)),
    ],
)
def test_cent_conservation_invariants(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    """Verify exact cent conservation and length invariants across varied inputs."""
    result = allocate_payout(gross_cents, tier, weights)
    assert len(result.shares_cents) == len(weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


def test_reject_negative_gross_cents() -> None:
    """Verify negative gross_cents raises ValueError."""
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(-1, FeeTier.PLUS, (1,))


def test_reject_empty_weights() -> None:
    """Verify empty weights tuple raises ValueError."""
    with pytest.raises(ValueError, match="empty"):
        allocate_payout(500, FeeTier.SOVEREIGN, ())


@pytest.mark.parametrize("bad_weights", [(2, 0), (2, -1), (0,)])
def test_reject_non_positive_weights(bad_weights: tuple[int, ...]) -> None:
    """Verify zero or negative weights raise ValueError."""
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(500, FeeTier.RETAIL, bad_weights)


def test_reject_unsupported_tier() -> None:
    """Verify unsupported fee tier raises ValueError."""
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(500, cast(FeeTier, "unknown"), (1, 1))
