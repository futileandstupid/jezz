import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_retail_even_split() -> None:
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1))
    assert result == SplitAllocation(
        fee_cents=35,
        net_cents=9_965,
        shares_cents=(4_983, 4_982),
    )
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_zero_gross_amount() -> None:
    result = allocate_payout(0, FeeTier.PRIME, (2, 3))
    assert result == SplitAllocation(
        fee_cents=0,
        net_cents=0,
        shares_cents=(0, 0),
    )


def test_internal_tier_remainder_distribution() -> None:
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))
    assert result == SplitAllocation(
        fee_cents=0,
        net_cents=100,
        shares_cents=(34, 33, 33),
    )


def test_sovereign_tier_split() -> None:
    result = allocate_payout(100_000, FeeTier.SOVEREIGN, (3, 1))
    assert result == SplitAllocation(
        fee_cents=30,
        net_cents=99_970,
        shares_cents=(74_978, 24_992),
    )


def test_plus_tier_split() -> None:
    result = allocate_payout(10_000, FeeTier.PLUS, (1, 3))
    assert result == SplitAllocation(
        fee_cents=20,
        net_cents=9_980,
        shares_cents=(2_495, 7_485),
    )


def test_negative_gross_cents_raises() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(-1, FeeTier.PLUS, (1,))


def test_empty_weights_raises() -> None:
    with pytest.raises(ValueError, match="empty"):
        allocate_payout(1_000, FeeTier.RETAIL, ())


@pytest.mark.parametrize("weights", [(2, 0), (2, -1), (0,), (-5,)])
def test_non_positive_weights_raises(weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(1_000, FeeTier.RETAIL, weights)


def test_invalid_tier_raises() -> None:
    with pytest.raises(ValueError, match="unsupported fee tier"):
        allocate_payout(1_000, "invalid", (1,))  # type: ignore[arg-type]


def test_split_allocation_forbids_extra_and_is_frozen() -> None:
    with pytest.raises(ValidationError):
        SplitAllocation(fee_cents=0, net_cents=10, shares_cents=(10,), extra=1)  # type: ignore[call-arg]

    allocation = SplitAllocation(fee_cents=0, net_cents=10, shares_cents=(10,))
    with pytest.raises(ValidationError):
        allocation.fee_cents = 5  # type: ignore[misc]


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (1, FeeTier.RETAIL, (1, 1, 1)),
        (99, FeeTier.PLUS, (1, 2, 3, 4)),
        (1_234_567, FeeTier.PRIME, (7, 13, 29)),
        (50_001, FeeTier.SOVEREIGN, (1, 1, 1, 1, 1)),
        (7, FeeTier.INTERNAL, (2, 3, 5)),
    ],
)
def test_cent_conservation_invariant(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
