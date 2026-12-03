"""Unit tests for the margin_engine package."""

from pydantic import ValidationError
import pytest

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator


def test_healthy_mixed_collateral_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000),
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=50_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=150_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=135_000,
        required_margin_cents=75_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_warning_zone_crypto_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=200_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=150_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=80_000,
        required_margin_cents=75_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )


def test_liquidation_triggered_corp_bond_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=50_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=40_000,
        required_margin_cents=80_000,
        shortfall_cents=40_000,
        status=MarginStatus.LIQUIDATE,
    )


def test_exact_zero_boundary_empty_positions_and_zero_loan() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    snapshot = evaluator.evaluate((), loan_cents=0)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


@pytest.mark.parametrize(
    ("asset_class", "market_value_cents", "expected_effective"),
    [
        (AssetClass.CASH, 10_000, 10_000),
        (AssetClass.TREASURY, 10_000, 9_500),
        (AssetClass.CORP_BOND, 10_000, 8_000),
        (AssetClass.EQUITY, 10_000, 7_000),
        (AssetClass.CRYPTO, 10_000, 4_000),
    ],
)
def test_all_asset_class_haircut_weights(
    asset_class: AssetClass,
    market_value_cents: int,
    expected_effective: int,
) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    positions = (
        CollateralPosition(symbol="TST", asset_class=asset_class, market_value_cents=market_value_cents),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=0)
    assert snapshot.effective_collateral_cents == expected_effective


def test_per_position_integer_floor_truncation() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    # Each 101 * 9_500 // 10_000 = 959_500 // 10_000 = 95 (not 95.95)
    # Two positions -> 95 + 95 = 190 (whereas (202 * 9_500) // 10_000 would be 191)
    positions = (
        CollateralPosition(symbol="T1", asset_class=AssetClass.TREASURY, market_value_cents=101),
        CollateralPosition(symbol="T2", asset_class=AssetClass.TREASURY, market_value_cents=101),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=1)
    assert snapshot.effective_collateral_cents == 190
    assert snapshot.required_margin_cents == 0


def test_boundary_equality_warning_and_healthy() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    # loan_cents = 10_000 -> required = 5_000, warn = 6_000
    at_required = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=5_000),),
        loan_cents=10_000,
    )
    assert at_required.status == MarginStatus.WARNING
    assert at_required.shortfall_cents == 0

    at_warn = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=6_000),),
        loan_cents=10_000,
    )
    assert at_warn.status == MarginStatus.HEALTHY
    assert at_warn.shortfall_cents == 0


def test_contract_validation_errors() -> None:
    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)

    with pytest.raises(ValidationError):
        CollateralPosition.model_validate(
            {
                "symbol": "USD",
                "asset_class": AssetClass.CASH,
                "market_value_cents": 100,
                "extra_field": "nope",
            }
        )

    with pytest.raises(ValidationError):
        CollateralPosition.model_validate(
            {
                "symbol": "USD",
                "asset_class": "real_estate",
                "market_value_cents": 100,
            }
        )

    with pytest.raises(ValidationError):
        MarginSnapshot.model_validate(
            {
                "effective_collateral_cents": 100,
                "required_margin_cents": 50,
                "shortfall_cents": 0,
                "status": MarginStatus.HEALTHY,
                "unexpected": 1,
            }
        )


@pytest.mark.parametrize("bad_maintenance", [0, -1, 10_001])
def test_evaluator_invalid_maintenance_bps(bad_maintenance: int) -> None:
    with pytest.raises(ValueError, match="maintenance_bps"):
        MarginPolicyEvaluator(maintenance_bps=bad_maintenance)


@pytest.mark.parametrize("bad_buffer", [-1, 10_001])
def test_evaluator_invalid_warning_buffer_bps(bad_buffer: int) -> None:
    with pytest.raises(ValueError, match="warning_buffer_bps"):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=bad_buffer)


def test_evaluator_negative_loan_cents() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError, match="loan_cents"):
        evaluator.evaluate((), loan_cents=-1)
