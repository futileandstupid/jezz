from pydantic import ValidationError
import pytest

from margin_engine.contracts import (
    ADVANCE_RATE_BPS,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator


def test_contracts_and_advance_rates() -> None:
    position = CollateralPosition(
        symbol="USD",
        asset_class=AssetClass.CASH,
        market_value_cents=50_000,
    )
    assert position.symbol == "USD"
    assert position.asset_class == AssetClass.CASH
    assert position.market_value_cents == 50_000

    snapshot = MarginSnapshot(
        effective_collateral_cents=50_000,
        required_margin_cents=40_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )
    assert snapshot.status == "healthy"
    assert set(ADVANCE_RATE_BPS.keys()) == set(AssetClass)
    assert ADVANCE_RATE_BPS[AssetClass.CASH] == 10_000
    assert ADVANCE_RATE_BPS[AssetClass.TREASURY] == 9_500
    assert ADVANCE_RATE_BPS[AssetClass.CORP_BOND] == 8_000
    assert ADVANCE_RATE_BPS[AssetClass.EQUITY] == 7_000
    assert ADVANCE_RATE_BPS[AssetClass.CRYPTO] == 4_000


def test_collateral_position_validation_errors() -> None:
    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=-1,
        )

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="XYZ",
            asset_class="real_estate",  # type: ignore[arg-type]
            market_value_cents=1_000,
        )


@pytest.mark.parametrize(
    ("maintenance_bps", "warning_buffer_bps"),
    [
        (1, 0),
        (10_000, 10_000),
        (8_000, 1_000),
    ],
)
def test_evaluator_valid_initialization(maintenance_bps: int, warning_buffer_bps: int) -> None:
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    assert evaluator.maintenance_bps == maintenance_bps
    assert evaluator.warning_buffer_bps == warning_buffer_bps


@pytest.mark.parametrize(
    ("maintenance_bps", "warning_buffer_bps"),
    [
        (0, 0),
        (-1, 0),
        (10_001, 0),
        (8_000, -1),
        (8_000, 10_001),
    ],
)
def test_evaluator_invalid_initialization(maintenance_bps: int, warning_buffer_bps: int) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(
            maintenance_bps=maintenance_bps,
            warning_buffer_bps=warning_buffer_bps,
        )


def test_healthy_diversified_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot.effective_collateral_cents == 120_000
    assert snapshot.required_margin_cents == 80_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_warning_state_between_thresholds() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=90_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot.effective_collateral_cents == 85_500
    assert snapshot.required_margin_cents == 80_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.WARNING


def test_liquidate_state_with_shortfall() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=150_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot.effective_collateral_cents == 60_000
    assert snapshot.required_margin_cents == 80_000
    assert snapshot.shortfall_cents == 20_000
    assert snapshot.status == MarginStatus.LIQUIDATE


def test_exact_boundary_equality() -> None:
    # warning_buffer_bps == 0: exact equality with required_margin_cents -> HEALTHY
    eval_zero_buf = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=0)
    corp_pos = (
        CollateralPosition(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=100_000),
    )
    snap_zero_buf = eval_zero_buf.evaluate(corp_pos, loan_cents=100_000)
    assert snap_zero_buf.effective_collateral_cents == 80_000
    assert snap_zero_buf.required_margin_cents == 80_000
    assert snap_zero_buf.shortfall_cents == 0
    assert snap_zero_buf.status == MarginStatus.HEALTHY

    # warning_buffer_bps > 0: exact equality with required_margin_cents -> WARNING
    eval_with_buf = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    snap_req_eq = eval_with_buf.evaluate(corp_pos, loan_cents=100_000)
    assert snap_req_eq.status == MarginStatus.WARNING
    assert snap_req_eq.shortfall_cents == 0

    # warning_buffer_bps > 0: exact equality with warning_threshold_cents -> HEALTHY
    cash_pos = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=90_000),
    )
    snap_warn_eq = eval_with_buf.evaluate(cash_pos, loan_cents=100_000)
    assert snap_warn_eq.status == MarginStatus.HEALTHY
    assert snap_warn_eq.shortfall_cents == 0


def test_per_position_integer_floor_truncation() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    positions = (
        CollateralPosition(symbol="UST1", asset_class=AssetClass.TREASURY, market_value_cents=1),
        CollateralPosition(symbol="UST2", asset_class=AssetClass.TREASURY, market_value_cents=1),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=0)

    assert snapshot.effective_collateral_cents == 0
    assert snapshot.required_margin_cents == 0
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_empty_positions_and_negative_loan() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    snapshot = evaluator.evaluate((), loan_cents=0)
    assert snapshot.effective_collateral_cents == 0
    assert snapshot.required_margin_cents == 0
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY

    with pytest.raises(ValueError):
        evaluator.evaluate((), loan_cents=-1)
