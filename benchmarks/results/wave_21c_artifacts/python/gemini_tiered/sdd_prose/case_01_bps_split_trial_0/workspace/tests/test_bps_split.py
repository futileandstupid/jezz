"""Unit tests for bps_split payout fee deduction and pro-rata allocation."""

from pydantic import ValidationError
import pytest

from bps_split import TIER_BPS, FeeTier, SplitAllocation, allocate_payout


def _assert_conservation(
    result: SplitAllocation,
    gross_cents: int,
    weights: tuple[int, ...],
) -> None:
    assert result.fee_cents + sum(result.shares_cents) == gross_cents
    assert sum(result.shares_cents) == result.net_cents
    assert len(result.shares_cents) == len(weights)


def test_fee_tier_members() -> None:
    assert FeeTier.RETAIL.value == "retail"
    assert FeeTier.PLUS.value == "plus"
    assert FeeTier.PRIME.value == "prime"
    assert FeeTier.SOVEREIGN.value == "sovereign"
    assert FeeTier.INTERNAL.value == "internal"
    assert len(FeeTier) == 5


def test_split_allocation_forbids_extra_fields() -> None:
    payload = {
        "fee_cents": 0,
        "net_cents": 100,
        "shares_cents": (100,),
        "extra_field": 1,
    }
    with pytest.raises(ValidationError):
        SplitAllocation.model_validate(payload)


def test_split_allocation_is_frozen() -> None:
    allocation = SplitAllocation(fee_cents=10, net_cents=90, shares_cents=(45, 45))
    with pytest.raises(ValidationError):
        allocation.fee_cents = 0  # type: ignore[misc]


@pytest.mark.parametrize(
    ("tier", "expected_bps", "gross_cents", "expected_fee"),
    [
        (FeeTier.RETAIL, 35, 100_000, 350),
        (FeeTier.PLUS, 20, 100_000, 200),
        (FeeTier.PRIME, 10, 100_000, 100),
        (FeeTier.SOVEREIGN, 3, 100_000, 30),
        (FeeTier.INTERNAL, 0, 100_000, 0),
        (FeeTier.PLUS, 20, 1_234, 2),
    ],
)
def test_fee_tiers_and_floor_truncation(
    tier: FeeTier,
    expected_bps: int,
    gross_cents: int,
    expected_fee: int,
) -> None:
    assert TIER_BPS[tier] == expected_bps
    result = allocate_payout(gross_cents, tier, (1,))
    assert result.fee_cents == expected_fee
    assert result.net_cents == gross_cents - expected_fee
    assert result.shares_cents == (gross_cents - expected_fee,)
    _assert_conservation(result, gross_cents, (1,))


@pytest.mark.parametrize(
    ("gross_cents", "tier", "weights", "expected_fee", "expected_net", "expected_shares"),
    [
        (100_000, FeeTier.RETAIL, (1, 1), 350, 99_650, (49_825, 49_825)),
        (10_000, FeeTier.INTERNAL, (1, 1, 1), 0, 10_000, (3_334, 3_333, 3_333)),
        (10_000, FeeTier.PRIME, (1, 2, 3), 10, 9_990, (1_665, 3_330, 4_995)),
        (10_003, FeeTier.SOVEREIGN, (1, 1, 2), 3, 10_000, (2_500, 2_500, 5_000)),
        (1_234, FeeTier.PLUS, (1, 1, 1), 2, 1_232, (411, 411, 410)),
        (0, FeeTier.RETAIL, (2, 3), 0, 0, (0, 0)),
        (10_000, FeeTier.RETAIL, (5,), 35, 9_965, (9_965,)),
    ],
)
def test_acceptance_scenarios_and_edge_cases(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
    expected_fee: int,
    expected_net: int,
    expected_shares: tuple[int, ...],
) -> None:
    result = allocate_payout(gross_cents, tier, weights)
    assert result.fee_cents == expected_fee
    assert result.net_cents == expected_net
    assert result.shares_cents == expected_shares
    _assert_conservation(result, gross_cents, weights)


def test_large_arbitrary_precision_conservation() -> None:
    gross_cents = 10**18 + 7
    weights = (3, 5, 7, 11)
    result = allocate_payout(gross_cents, FeeTier.SOVEREIGN, weights)
    expected_fee = (gross_cents * 3) // 10_000
    assert result.fee_cents == expected_fee
    _assert_conservation(result, gross_cents, weights)


def test_reject_negative_gross_cents() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        allocate_payout(-1, FeeTier.INTERNAL, (1,))


def test_reject_empty_weights() -> None:
    with pytest.raises(ValueError, match="empty"):
        allocate_payout(1_000, FeeTier.RETAIL, ())


@pytest.mark.parametrize("bad_weights", [(2, 0, 3), (2, -1), (0,)])
def test_reject_non_positive_weights(bad_weights: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="positive"):
        allocate_payout(1_000, FeeTier.PLUS, bad_weights)


def test_reject_unrecognized_tier() -> None:
    with pytest.raises(ValueError, match="Unsupported fee tier"):
        allocate_payout(1_000, "gold", (1,))  # type: ignore[arg-type]
