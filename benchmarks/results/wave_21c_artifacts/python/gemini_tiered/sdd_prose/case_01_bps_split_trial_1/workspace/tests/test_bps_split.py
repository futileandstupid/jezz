import pytest
from pydantic import ValidationError

from bps_split import TIER_BPS, FeeTier, SplitAllocation, allocate_payout


@pytest.mark.parametrize(
    ("tier", "expected_bps", "expected_fee", "expected_net", "expected_shares"),
    [
        (FeeTier.RETAIL, 35, 350, 99_650, (49_825, 49_825)),
        (FeeTier.PLUS, 20, 200, 99_800, (49_900, 49_900)),
        (FeeTier.PRIME, 10, 100, 99_900, (49_950, 49_950)),
        (FeeTier.SOVEREIGN, 3, 30, 99_970, (49_985, 49_985)),
        (FeeTier.INTERNAL, 0, 0, 100_000, (50_000, 50_000)),
    ],
)
def test_all_fee_tiers_and_conservation(
    tier: FeeTier,
    expected_bps: int,
    expected_fee: int,
    expected_net: int,
    expected_shares: tuple[int, ...],
) -> None:
    assert TIER_BPS[tier] == expected_bps
    gross_cents = 100_000
    result = allocate_payout(gross_cents=gross_cents, tier=tier, weights=(1, 1))

    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert result.shares_cents == expected_shares
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


def test_single_cent_remainder_distribution() -> None:
    result = allocate_payout(gross_cents=100, tier=FeeTier.INTERNAL, weights=(1, 1, 1))

    assert result.fee_cents == 0
    assert result.net_cents == 100
    assert result.shares_cents == (34, 33, 33)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == 100


def test_multi_cent_remainder_distribution() -> None:
    result = allocate_payout(gross_cents=10, tier=FeeTier.INTERNAL, weights=(1, 1, 1, 1))

    assert result.fee_cents == 0
    assert result.net_cents == 10
    assert result.shares_cents == (3, 3, 2, 2)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == 10


def test_asymmetric_weights_with_sovereign_tier() -> None:
    result = allocate_payout(gross_cents=50_000, tier=FeeTier.SOVEREIGN, weights=(2, 3, 5))

    assert result.fee_cents == 15
    assert result.net_cents == 49_985
    assert result.shares_cents == (9_997, 14_996, 24_992)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == 50_000


def test_zero_gross_payout() -> None:
    result = allocate_payout(gross_cents=0, tier=FeeTier.PRIME, weights=(3, 7))

    assert result.fee_cents == 0
    assert result.net_cents == 0
    assert result.shares_cents == (0, 0)
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == 0


def test_single_recipient_receives_full_net_cents() -> None:
    result = allocate_payout(gross_cents=12_345, tier=FeeTier.PLUS, weights=(1,))

    assert result.fee_cents == 24
    assert result.net_cents == 12_321
    assert result.shares_cents == (12_321,)
    assert result.fee_cents + sum(result.shares_cents) == 12_345


def test_large_integer_payout_precision() -> None:
    gross_cents = 10**18
    result = allocate_payout(gross_cents=gross_cents, tier=FeeTier.RETAIL, weights=(1, 2, 3))

    expected_fee = (gross_cents * 35) // 10_000
    expected_net = gross_cents - expected_fee
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert sum(result.shares_cents) == result.net_cents
    assert result.fee_cents + sum(result.shares_cents) == gross_cents


def test_negative_gross_cents_raises_value_error() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(gross_cents=-1, tier=FeeTier.RETAIL, weights=(1,))


def test_empty_weights_raises_value_error() -> None:
    with pytest.raises(ValueError, match="empty"):
        allocate_payout(gross_cents=1_000, tier=FeeTier.PLUS, weights=())


@pytest.mark.parametrize("bad_weights", [(5, 0), (5, -2), (0,), (-1,)])
def test_non_positive_weights_raise_value_error(bad_weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(gross_cents=1_000, tier=FeeTier.PLUS, weights=bad_weights)


@pytest.mark.parametrize("bad_tier", ["retail", "unknown", 123])
def test_invalid_tier_raises_value_error(bad_tier: object) -> None:
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(gross_cents=1_000, tier=bad_tier, weights=(1,))  # type: ignore[arg-type]


def test_split_allocation_rejects_extra_fields() -> None:
    payload = {
        "fee_cents": 0,
        "net_cents": 100,
        "shares_cents": (100,),
        "extra_field": 1,
    }
    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(payload)
