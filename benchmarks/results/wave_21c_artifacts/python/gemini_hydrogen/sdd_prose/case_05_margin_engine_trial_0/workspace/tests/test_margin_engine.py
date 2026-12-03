"""Unit tests for the margin_engine package."""

import pytest
from pydantic import ValidationError

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator


@pytest.mark.parametrize(
    ("asset_class", "market_value_cents", "expected_effective"),
    [
        (AssetClass.CASH, 10_000, 10_000),
        (AssetClass.TREASURY, 10_000, 9_500),
        (AssetClass.CORP_BOND, 10_000, 8_000),
        (AssetClass.EQUITY, 10_000, 7_000),
        (AssetClass.CRYPTO, 10_000, 4_000),
        # Odd cent amounts verify exact integer floor division without float rounding
        (AssetClass.TREASURY, 10_001, 9_500),
        (AssetClass.EQUITY, 3, 2),
        (AssetClass.CRYPTO, 2, 0),
    ],
)
def test_asset_class_haircut_weights_and_floor_division(
    asset_class: AssetClass,
    market_value_cents: int,
    expected_effective: int,
) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    snapshot = evaluator.evaluate(
        positions=(
            CollateralPosition(
                symbol="TEST",
                asset_class=asset_class,
                market_value_cents=market_value_cents,
            ),
        ),
        loan_cents=0,
    )
    assert snapshot.effective_collateral_cents == expected_effective


def test_healthy_multi_asset_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000
        ),
        CollateralPosition(
            symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000
        ),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=100_000)

    assert snapshot.effective_collateral_cents == 120_000
    assert snapshot.required_margin_cents == 80_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_warning_band_triggers_between_required_and_warning_thresholds() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=105_000
        ),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=100_000)

    assert snapshot.effective_collateral_cents == 84_000
    assert snapshot.required_margin_cents == 80_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.WARNING


def test_liquidation_triggered_below_required_margin() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000
        ),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=100_000)

    assert snapshot.effective_collateral_cents == 40_000
    assert snapshot.required_margin_cents == 80_000
    assert snapshot.shortfall_cents == 40_000
    assert snapshot.status == MarginStatus.LIQUIDATE


def test_boundary_equality_zero_warning_buffer_and_empty_positions() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    snapshot = evaluator.evaluate(positions=(), loan_cents=0)

    assert snapshot.effective_collateral_cents == 0
    assert snapshot.required_margin_cents == 0
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


@pytest.mark.parametrize("maintenance_bps", [0, -1, 10_001])
def test_invalid_maintenance_bps_raises_value_error(maintenance_bps: int) -> None:
    with pytest.raises(ValueError, match="maintenance_bps"):
        MarginPolicyEvaluator(maintenance_bps=maintenance_bps)


@pytest.mark.parametrize("warning_buffer_bps", [-1, 10_001])
def test_invalid_warning_buffer_bps_raises_value_error(
    warning_buffer_bps: int,
) -> None:
    with pytest.raises(ValueError, match="warning_buffer_bps"):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=warning_buffer_bps)


def test_valid_boundary_policy_parameters() -> None:
    low = MarginPolicyEvaluator(maintenance_bps=1, warning_buffer_bps=0)
    high = MarginPolicyEvaluator(maintenance_bps=10_000, warning_buffer_bps=10_000)
    assert low.maintenance_bps == 1
    assert low.warning_buffer_bps == 0
    assert high.maintenance_bps == 10_000
    assert high.warning_buffer_bps == 10_000


def test_negative_loan_cents_raises_value_error() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError, match="loan_cents"):
        evaluator.evaluate(positions=(), loan_cents=-1)


def test_collateral_position_validation_errors() -> None:
    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1
        )

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=100,
            unexpected_field="bad",
        )  # type: ignore[call-arg]


def test_margin_snapshot_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        MarginSnapshot(
            effective_collateral_cents=100,
            required_margin_cents=50,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
            extra_field=123,
        )  # type: ignore[call-arg]
