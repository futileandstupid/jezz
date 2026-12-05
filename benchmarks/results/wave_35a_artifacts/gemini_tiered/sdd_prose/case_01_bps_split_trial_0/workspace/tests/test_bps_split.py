import pytest
from pydantic import ValidationError

from bps_split import FeeTier, SplitAllocation, allocate_payout


def test_fee_tier_members_and_values() -> None:
    assert FeeTier.RETAIL.value == "retail"
    assert FeeTier.PLUS.value == "plus"
    assert FeeTier.PRIME.value == "prime"
    assert FeeTier.SOVEREIGN.value == "sovereign"
    assert FeeTier.INTERNAL.value == "internal"
    assert list(FeeTier) == [
        FeeTier.RETAIL,
        FeeTier.PLUS,
        FeeTier.PRIME,
        FeeTier.SOVEREIGN,
        FeeTier.INTERNAL,
    ]


def test_split_allocation_contract_immutability_and_extra_forbid() -> None:
    allocation = SplitAllocation(
        fee_cents=35,
        net_cents=9_965,
        shares_cents=(3322, 3322, 3321),
    )
    assert allocation.fee_cents == 35
    assert allocation.net_cents == 9_965
    assert allocation.shares_cents == (3322, 3322, 3321)

    serialized = allocation.model_dump_json()
    round_tripped = SplitAllocation.model_validate_json(serialized)
    assert round_tripped == allocation

    with pytest.raises(ValidationError):
        allocation.fee_cents = 0  # type: ignore[misc]

    with pytest.raises(ValidationError):
        SplitAllocation(  # type: ignore[call-arg]
            fee_cents=0,
            net_cents=100,
            shares_cents=(100,),
            unexpected="bad",
        )


@pytest.mark.parametrize(
    ("tier", "expected_fee", "expected_net"),
    [
        (FeeTier.RETAIL, 350, 99_650),
        (FeeTier.PLUS, 200, 99_800),
        (FeeTier.PRIME, 100, 99_900),
        (FeeTier.SOVEREIGN, 30, 99_970),
        (FeeTier.INTERNAL, 0, 100_000),
    ],
)
def test_fee_tiers_basis_point_accuracy(
    tier: FeeTier,
    expected_fee: int,
    expected_net: int,
) -> None:
    result = allocate_payout(100_000, tier, (1,))
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert result.shares_cents == (expected_net,)


def test_small_gross_floor_fee_is_zero() -> None:
    result = allocate_payout(10, FeeTier.RETAIL, (1, 1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 10
    assert result.shares_cents == (4, 3, 3)
    assert result.fee_cents + sum(result.shares_cents) == 10


def test_retail_equal_split_with_remainder() -> None:
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (3322, 3322, 3321)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_internal_uneven_weighted_split_with_remainder() -> None:
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 2, 3))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (17, 33, 50)
    assert result.fee_cents + sum(result.shares_cents) == 100


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (1, FeeTier.RETAIL, (1, 1, 1)),
        (999, FeeTier.PLUS, (3, 5, 7, 11)),
        (123_456_789, FeeTier.PRIME, (10, 20, 30, 40)),
        (77_777, FeeTier.SOVEREIGN, (1, 2, 3, 4, 5)),
        (54_321, FeeTier.INTERNAL, (7, 13)),
    ],
)
def test_strict_cent_conservation_invariants(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert result.fee_cents + result.net_cents == gross_cents
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert len(result.shares_cents) == len(weights)


def test_zero_gross_payout_with_valid_weights() -> None:
    result = allocate_payout(0, FeeTier.PRIME, (2, 5))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


def test_large_integer_precision_without_float_drift() -> None:
    gross_cents = 10**18 + 7
    result = allocate_payout(gross_cents, FeeTier.SOVEREIGN, (1, 2, 4))
    expected_fee = (gross_cents * 3) // 10_000
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


def test_reject_negative_gross_cents() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(-1, FeeTier.RETAIL, (1,))
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(-100_000, FeeTier.INTERNAL, (1, 2))


def test_reject_empty_weights() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        allocate_payout(1_000, FeeTier.PLUS, ())


@pytest.mark.parametrize("bad_weights", [(2, 0, 3), (2, -1, 3), (0,), (-5,)])
def test_reject_non_positive_weights(bad_weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="strictly positive"):
        allocate_payout(1_000, FeeTier.SOVEREIGN, bad_weights)


def test_reject_unsupported_tier() -> None:
    with pytest.raises(ValueError, match="unsupported fee tier"):
        allocate_payout(1_000, "unknown", (1,))  # type: ignore[arg-type]
