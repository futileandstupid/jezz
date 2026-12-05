"""Unit tests for the integer-exact margin engine."""

import pytest
from pydantic import ValidationError

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import ASSET_WEIGHT_BPS, MarginPolicyEvaluator


@pytest.mark.parametrize(
    ("asset_class", "expected_bps", "market_value_cents", "expected_effective"),
    [
        (AssetClass.CASH, 10_000, 10_001, 10_001),
        (AssetClass.TREASURY, 9_500, 10_001, 9_500),
        (AssetClass.CORP_BOND, 8_000, 10_001, 8_000),
        (AssetClass.EQUITY, 7_000, 10_001, 7_000),
        (AssetClass.CRYPTO, 4_000, 10_001, 4_000),
    ],
)
def test_asset_class_weighting_and_floor_truncation(
    asset_class: AssetClass,
    expected_bps: int,
    market_value_cents: int,
    expected_effective: int,
) -> None:
    assert ASSET_WEIGHT_BPS[asset_class] == expected_bps
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    position = CollateralPosition(
        symbol="TEST",
        asset_class=asset_class,
        market_value_cents=market_value_cents,
    )
    snapshot = evaluator.evaluate((position,), loan_cents=0)
    assert snapshot.effective_collateral_cents == expected_effective


def test_mixed_asset_classes_per_position_floor_truncation() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=0)
    positions = (
        CollateralPosition(
            symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_001
        ),
        CollateralPosition(
            symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=10_001
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=20_000)
    assert snapshot.effective_collateral_cents == 17_500
    assert snapshot.required_margin_cents == 16_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_healthy_portfolio_above_warning_threshold() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=70_000
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot.effective_collateral_cents == 70_000
    assert snapshot.required_margin_cents == 50_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_warning_band_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=75_000
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot.effective_collateral_cents == 52_500
    assert snapshot.required_margin_cents == 50_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.WARNING


def test_liquidate_portfolio_with_shortfall() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot.effective_collateral_cents == 40_000
    assert snapshot.required_margin_cents == 50_000
    assert snapshot.shortfall_cents == 10_000
    assert snapshot.status == MarginStatus.LIQUIDATE


def test_status_exact_boundaries() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    # required_margin = 50_000, warn = 60_000
    at_warn = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=60_000),),
        loan_cents=100_000,
    )
    assert at_warn.status == MarginStatus.HEALTHY
    assert at_warn.shortfall_cents == 0

    at_required = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),),
        loan_cents=100_000,
    )
    assert at_required.status == MarginStatus.WARNING
    assert at_required.shortfall_cents == 0

    zero_buffer = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    at_required_no_buffer = zero_buffer.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),),
        loan_cents=100_000,
    )
    assert at_required_no_buffer.status == MarginStatus.HEALTHY


def test_empty_positions_and_zero_values() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)

    zero_loan = evaluator.evaluate((), 0)
    assert zero_loan.effective_collateral_cents == 0
    assert zero_loan.required_margin_cents == 0
    assert zero_loan.shortfall_cents == 0
    assert zero_loan.status == MarginStatus.HEALTHY

    positive_loan = evaluator.evaluate((), 10_000)
    assert positive_loan.effective_collateral_cents == 0
    assert positive_loan.required_margin_cents == 5_000
    assert positive_loan.shortfall_cents == 5_000
    assert positive_loan.status == MarginStatus.LIQUIDATE

    zero_pos = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=0),),
        loan_cents=10_000,
    )
    assert zero_pos.effective_collateral_cents == 0
    assert zero_pos.shortfall_cents == 5_000
    assert zero_pos.status == MarginStatus.LIQUIDATE


@pytest.mark.parametrize("maintenance_bps", [0, -1, 10_001])
def test_invalid_maintenance_bps_raises_value_error(maintenance_bps: int) -> None:
    with pytest.raises(ValueError, match="maintenance_bps"):
        MarginPolicyEvaluator(maintenance_bps=maintenance_bps)


@pytest.mark.parametrize("warning_buffer_bps", [-1, 10_001])
def test_invalid_warning_buffer_bps_raises_value_error(warning_buffer_bps: int) -> None:
    with pytest.raises(ValueError, match="warning_buffer_bps"):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=warning_buffer_bps)


def test_valid_boundary_bps_succeed() -> None:
    e1 = MarginPolicyEvaluator(maintenance_bps=1, warning_buffer_bps=0)
    assert e1.maintenance_bps == 1
    assert e1.warning_buffer_bps == 0

    e2 = MarginPolicyEvaluator(maintenance_bps=10_000, warning_buffer_bps=10_000)
    assert e2.maintenance_bps == 10_000
    assert e2.warning_buffer_bps == 10_000


def test_negative_loan_cents_raises_value_error() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError, match="loan_cents"):
        evaluator.evaluate((), -1)


def test_model_validation_rejects_negative_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=-1
        )

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="CASH",
            asset_class=AssetClass.CASH,
            market_value_cents=100,
            unexpected="nope",
        )  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        MarginSnapshot(
            effective_collateral_cents=100,
            required_margin_cents=50,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
            extra_field=123,
        )  # type: ignore[call-arg]
