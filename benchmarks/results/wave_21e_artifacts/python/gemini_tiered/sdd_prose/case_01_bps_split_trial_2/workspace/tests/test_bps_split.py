from typing import Any

import pytest
from pydantic import ValidationError

from bps_split import TIER_BPS, FeeTier, SplitAllocation, allocate_payout


@pytest.mark.parametrize(
    ("tier", "expected_bps", "expected_fee", "expected_net"),
    [
        (FeeTier.RETAIL, 35, 350, 99_650),
        (FeeTier.PLUS, 20, 200, 99_800),
        (FeeTier.PRIME, 10, 100, 99_900),
        (FeeTier.SOVEREIGN, 3, 30, 99_970),
        (FeeTier.INTERNAL, 0, 0, 100_000),
    ],
)
def test_all_fee_tiers(
    tier: FeeTier,
    expected_bps: int,
    expected_fee: int,
    expected_net: int,
) -> None:
    assert TIER_BPS[tier] == expected_bps
    result = allocate_payout(100_000, tier, (1,))
    assert result == SplitAllocation(
        fee_cents=expected_fee,
        net_cents=expected_net,
        shares_cents=(expected_net,),
    )


def test_equal_weights_remainder_distribution() -> None:
    result = allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))
    assert result.fee_cents == 35
    assert result.net_cents == 9_965
    assert result.shares_cents == (3_322, 3_322, 3_321)
    assert result.fee_cents + sum(result.shares_cents) == 10_000


def test_asymmetric_weights_remainder_distribution() -> None:
    result = allocate_payout(100, FeeTier.INTERNAL, (1, 2, 4))
    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (15, 28, 57)
    assert result.fee_cents + sum(result.shares_cents) == 100


def test_zero_gross_cents() -> None:
    result = allocate_payout(0, FeeTier.RETAIL, (3, 7))
    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)


def test_small_gross_yields_zero_fee() -> None:
    result = allocate_payout(250, FeeTier.RETAIL, (1, 1))
    assert result.fee_cents == 0
    assert result.net_cents == 250
    assert result.shares_cents == (125, 125)


def test_single_recipient_receives_full_net() -> None:
    result = allocate_payout(12_345, FeeTier.PRIME, (5,))
    assert result.fee_cents == 12
    assert result.net_cents == 12_333
    assert result.shares_cents == (12_333,)


def test_large_arbitrary_precision_payout() -> None:
    gross = 10**18 + 7
    result = allocate_payout(gross, FeeTier.SOVEREIGN, (3, 5, 11))
    assert result.fee_cents + sum(result.shares_cents) == gross
    assert sum(result.shares_cents) == result.net_cents
    assert len(result.shares_cents) == 3


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights"),
    [
        (0, FeeTier.INTERNAL, (1,)),
        (1, FeeTier.RETAIL, (1, 1, 1)),
        (999, FeeTier.PLUS, (2, 3, 5, 7)),
        (50_001, FeeTier.PRIME, (10, 20, 30)),
        (1_000_003, FeeTier.SOVEREIGN, (1, 1, 1, 1, 1, 1, 1)),
    ],
)
def test_conservation_invariants(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == result.net_cents
    assert len(result.shares_cents) == len(weights)


@pytest.mark.parametrize("bad_gross", [-1, -10_000, True, False])
def test_rejects_invalid_gross_cents(bad_gross: Any) -> None:
    with pytest.raises(ValueError, match="gross_cents"):
        allocate_payout(bad_gross, FeeTier.PLUS, (1,))


def test_rejects_empty_weights() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        allocate_payout(1_000, FeeTier.PRIME, ())


@pytest.mark.parametrize(
    "bad_weights",
    [
        (0,),
        (2, 0, 3),
        (2, -1, 3),
        (True, 2),
        (1, False),
    ],
)
def test_rejects_invalid_weights(bad_weights: tuple[Any, ...]) -> None:
    with pytest.raises(ValueError, match="weights"):
        allocate_payout(1_000, FeeTier.SOVEREIGN, bad_weights)


@pytest.mark.parametrize("bad_tier", ["unknown", "RETAIL", None, 35])
def test_rejects_unsupported_tier(bad_tier: Any) -> None:
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, bad_tier, (1,))


def test_split_allocation_forbids_extra_fields_and_is_frozen() -> None:
    with pytest.raises(ValidationError):
        SplitAllocation(  # type: ignore[call-arg]
            fee_cents=0,
            net_cents=100,
            shares_cents=(100,),
            currency="USD",
        )

    allocation = SplitAllocation(fee_cents=0, net_cents=100, shares_cents=(100,))
    with pytest.raises(ValidationError):
        allocation.fee_cents = 1  # type: ignore[misc]
