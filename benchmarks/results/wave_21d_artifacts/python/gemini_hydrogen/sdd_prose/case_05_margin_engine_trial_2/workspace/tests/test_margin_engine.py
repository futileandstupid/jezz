import pytest
from pydantic import ValidationError

from margin_engine.contracts import (
    ASSET_CLASS_ADVANCE_BPS,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator


def test_healthy_mixed_asset_class_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000),
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=10_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=20_000)

    assert snapshot.effective_collateral_cents == 14_000
    assert snapshot.required_margin_cents == 10_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_all_asset_class_advance_rates() -> None:
    assert ASSET_CLASS_ADVANCE_BPS == {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    positions = (
        CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=10_000),
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_000),
        CollateralPosition(symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),
        CollateralPosition(symbol="EQ", asset_class=AssetClass.EQUITY, market_value_cents=10_000),
        CollateralPosition(symbol="CRY", asset_class=AssetClass.CRYPTO, market_value_cents=10_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=20_000)
    assert snapshot.effective_collateral_cents == 38_500
    assert snapshot.status == MarginStatus.HEALTHY


def test_warning_band_classification() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=15_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=20_000)

    assert snapshot.effective_collateral_cents == 10_500
    assert snapshot.required_margin_cents == 10_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.WARNING


def test_liquidation_with_exact_shortfall() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=0)
    positions = (
        CollateralPosition(symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=15_000)

    assert snapshot.effective_collateral_cents == 8_000
    assert snapshot.required_margin_cents == 12_000
    assert snapshot.shortfall_cents == 4_000
    assert snapshot.status == MarginStatus.LIQUIDATE


def test_exact_integer_floor_truncation() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    positions = (
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=3),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=1)

    assert snapshot.effective_collateral_cents == 2
    assert snapshot.required_margin_cents == 0
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_zero_warning_buffer_collapses_warning_band() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=20_000)

    assert snapshot.effective_collateral_cents == 10_000
    assert snapshot.required_margin_cents == 10_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_empty_portfolio_and_zero_loan() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)

    empty_with_loan = evaluator.evaluate((), loan_cents=10_000)
    assert empty_with_loan.effective_collateral_cents == 0
    assert empty_with_loan.required_margin_cents == 5_000
    assert empty_with_loan.shortfall_cents == 5_000
    assert empty_with_loan.status == MarginStatus.LIQUIDATE

    empty_zero_loan = evaluator.evaluate((), loan_cents=0)
    assert empty_zero_loan.effective_collateral_cents == 0
    assert empty_zero_loan.required_margin_cents == 0
    assert empty_zero_loan.shortfall_cents == 0
    assert empty_zero_loan.status == MarginStatus.HEALTHY


@pytest.mark.parametrize(
    "maintenance_bps",
    [0, -1, 10_001, True, False, 5000.0, "5000"],
)
def test_invalid_maintenance_bps_raises_value_error(maintenance_bps: object) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=maintenance_bps)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "warning_buffer_bps",
    [-1, 10_001, True, False, 0.5, "100"],
)
def test_invalid_warning_buffer_bps_raises_value_error(warning_buffer_bps: object) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=warning_buffer_bps)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "loan_cents",
    [-1, True, False, 100.0, "100"],
)
def test_invalid_loan_cents_raises_value_error(loan_cents: object) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError):
        evaluator.evaluate((), loan_cents=loan_cents)  # type: ignore[arg-type]


def test_contract_validation_errors() -> None:
    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=100,
            extra_field="unexpected",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        MarginSnapshot(
            effective_collateral_cents=100,
            required_margin_cents=50,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
            extra_field=123,  # type: ignore[call-arg]
        )
