"""Unit tests for margin_engine contracts and MarginPolicyEvaluator."""

import pytest
from pydantic import ValidationError

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import (
    COLLATERAL_WEIGHT_BPS,
    MarginPolicyEvaluator,
)


def test_enum_members_and_values() -> None:
    assert {member.name: member.value for member in AssetClass} == {
        "CASH": "cash",
        "TREASURY": "treasury",
        "CORP_BOND": "corp_bond",
        "EQUITY": "equity",
        "CRYPTO": "crypto",
    }
    assert {member.name: member.value for member in MarginStatus} == {
        "HEALTHY": "healthy",
        "WARNING": "warning",
        "LIQUIDATE": "liquidate",
    }


def test_collateral_position_and_snapshot_validation_and_json_roundtrip() -> None:
    pos = CollateralPosition.model_validate_json(
        '{"symbol": "USD", "asset_class": "cash", "market_value_cents": 0}'
    )
    assert pos.symbol == "USD"
    assert pos.asset_class is AssetClass.CASH
    assert pos.market_value_cents == 0

    snap = MarginSnapshot(
        effective_collateral_cents=100,
        required_margin_cents=50,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )
    round_tripped = MarginSnapshot.model_validate_json(snap.model_dump_json())
    assert round_tripped == snap


def test_contract_rejects_invalid_values_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)

    with pytest.raises(ValidationError):
        CollateralPosition.model_validate_json(
            '{"symbol": "USD", "asset_class": "real_estate", "market_value_cents": 100}'
        )

    with pytest.raises(ValidationError):
        CollateralPosition.model_validate_json(
            '{"symbol": "USD", "asset_class": "cash", "market_value_cents": 100, "extra_field": 1}'
        )

    with pytest.raises(ValidationError):
        MarginSnapshot.model_validate_json(
            '{"effective_collateral_cents": 100, "required_margin_cents": 50, '
            '"shortfall_cents": 0, "status": "healthy", "extra": true}'
        )


def test_collateral_weight_lookup_table() -> None:
    assert COLLATERAL_WEIGHT_BPS == {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }


@pytest.mark.parametrize(
    ("maintenance_bps", "warning_buffer_bps"),
    [
        (1, 0),
        (10_000, 10_000),
        (5_000, 1_000),
    ],
)
def test_evaluator_valid_configuration_boundaries(
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    assert isinstance(evaluator, MarginPolicyEvaluator)


@pytest.mark.parametrize(
    ("maintenance_bps", "warning_buffer_bps"),
    [
        (0, 0),
        (-1, 0),
        (10_001, 0),
        (5_000, -1),
        (5_000, 10_001),
        (True, 0),
        (5_000, False),
    ],
)
def test_evaluator_invalid_configuration_raises_value_error(
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(
            maintenance_bps=maintenance_bps,
            warning_buffer_bps=warning_buffer_bps,
        )


@pytest.mark.parametrize(
    ("asset_class", "market_value_cents", "expected_effective"),
    [
        (AssetClass.CASH, 100_000, 100_000),
        (AssetClass.TREASURY, 100_000, 95_000),
        (AssetClass.CORP_BOND, 100_000, 80_000),
        (AssetClass.EQUITY, 100_000, 70_000),
        (AssetClass.CRYPTO, 100_000, 40_000),
    ],
)
def test_individual_asset_class_weights(
    asset_class: AssetClass,
    market_value_cents: int,
    expected_effective: int,
) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    pos = CollateralPosition(symbol="ASSET", asset_class=asset_class, market_value_cents=market_value_cents)
    snapshot = evaluator.evaluate((pos,), loan_cents=0)
    assert snapshot.effective_collateral_cents == expected_effective


def test_acceptance_healthy_multi_asset_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000),
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=200_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=170_000,
        required_margin_cents=100_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_acceptance_warning_zone() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=275_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=200_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=110_000,
        required_margin_cents=100_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )


def test_acceptance_liquidate_with_shortfall() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=100_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=150_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=95_000,
        required_margin_cents=120_000,
        shortfall_cents=25_000,
        status=MarginStatus.LIQUIDATE,
    )


def test_exact_integer_floor_division_precision() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=0)
    positions = (
        CollateralPosition(symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=10_001),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=10_001)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=8_000,
        required_margin_cents=3_333,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_zero_loan_and_empty_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    assert evaluator.evaluate((), loan_cents=0) == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )
    assert evaluator.evaluate((), loan_cents=10_000) == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=5_000,
        shortfall_cents=5_000,
        status=MarginStatus.LIQUIDATE,
    )


def test_boundary_equality_at_required_and_warning_thresholds() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)

    at_required = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),),
        loan_cents=100_000,
    )
    assert at_required.status is MarginStatus.WARNING
    assert at_required.shortfall_cents == 0

    at_warning = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=60_000),),
        loan_cents=100_000,
    )
    assert at_warning.status is MarginStatus.HEALTHY
    assert at_warning.shortfall_cents == 0

    below_required = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=49_999),),
        loan_cents=100_000,
    )
    assert below_required.status is MarginStatus.LIQUIDATE
    assert below_required.shortfall_cents == 1

    zero_buffer_evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    at_required_no_buffer = zero_buffer_evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),),
        loan_cents=100_000,
    )
    assert at_required_no_buffer.status is MarginStatus.HEALTHY
    assert at_required_no_buffer.shortfall_cents == 0


@pytest.mark.parametrize("invalid_loan", [-1, True, False])
def test_negative_or_boolean_loan_raises_value_error(invalid_loan: int) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError):
        evaluator.evaluate((), loan_cents=invalid_loan)
