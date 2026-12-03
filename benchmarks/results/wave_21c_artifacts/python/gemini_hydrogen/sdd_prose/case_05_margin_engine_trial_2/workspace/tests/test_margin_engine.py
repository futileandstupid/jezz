"""Unit tests for the Margin Policy Engine."""

import pytest
from pydantic import ValidationError

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator


def test_enum_values() -> None:
    """Verify exact StrEnum string values for AssetClass and MarginStatus."""
    assert AssetClass.CASH == "cash"
    assert AssetClass.TREASURY == "treasury"
    assert AssetClass.CORP_BOND == "corp_bond"
    assert AssetClass.EQUITY == "equity"
    assert AssetClass.CRYPTO == "crypto"

    assert MarginStatus.HEALTHY == "healthy"
    assert MarginStatus.WARNING == "warning"
    assert MarginStatus.LIQUIDATE == "liquidate"


def test_collateral_position_validation_and_immutability() -> None:
    """Verify CollateralPosition rejects negative values, extra fields, and mutation."""
    pos = CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=0)
    assert pos.market_value_cents == 0

    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)

    with pytest.raises(ValidationError):
        CollateralPosition(  # type: ignore[call-arg]
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=100,
            unexpected="nope",
        )

    with pytest.raises(ValidationError):
        pos.market_value_cents = 500  # type: ignore[misc]


def test_margin_snapshot_immutability_and_extra_forbid() -> None:
    """Verify MarginSnapshot is immutable and forbids extra fields."""
    snap = MarginSnapshot(
        effective_collateral_cents=100,
        required_margin_cents=50,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )
    with pytest.raises(ValidationError):
        snap.shortfall_cents = 10  # type: ignore[misc]

    with pytest.raises(ValidationError):
        MarginSnapshot(  # type: ignore[call-arg]
            effective_collateral_cents=100,
            required_margin_cents=50,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
            extra_field=1,
        )


@pytest.mark.parametrize("bad_maintenance", [0, -1, 10_001, True, False, 5000.0, "5000"])
def test_evaluator_invalid_maintenance_bps(bad_maintenance: object) -> None:
    """Reject out-of-range or non-int maintenance_bps."""
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=bad_maintenance)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_buffer", [-1, 10_001, True, False, 100.0, "100"])
def test_evaluator_invalid_warning_buffer_bps(bad_buffer: object) -> None:
    """Reject out-of-range or non-int warning_buffer_bps."""
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=bad_buffer)  # type: ignore[arg-type]


def test_evaluator_valid_boundary_configs() -> None:
    """Accept valid boundary values for maintenance_bps and warning_buffer_bps."""
    low = MarginPolicyEvaluator(maintenance_bps=1, warning_buffer_bps=0)
    assert low.maintenance_bps == 1
    assert low.warning_buffer_bps == 0

    high = MarginPolicyEvaluator(maintenance_bps=10_000, warning_buffer_bps=10_000)
    assert high.maintenance_bps == 10_000
    assert high.warning_buffer_bps == 10_000


@pytest.mark.parametrize("bad_loan", [-1, True, False, 100.0, "100"])
def test_evaluate_invalid_loan_cents(bad_loan: object) -> None:
    """Reject negative or non-int loan_cents."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError):
        evaluator.evaluate((), bad_loan)  # type: ignore[arg-type]


def test_healthy_portfolio_above_warning_threshold() -> None:
    """Healthy portfolio with CASH and EQUITY above warning threshold."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000),
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=200_000)
    assert snapshot.effective_collateral_cents == 170_000
    assert snapshot.required_margin_cents == 100_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status is MarginStatus.HEALTHY


def test_warning_band_between_required_and_warning_thresholds() -> None:
    """CORP_BOND position in warning band yields WARNING with zero shortfall."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="BOND",
            asset_class=AssetClass.CORP_BOND,
            market_value_cents=137_500,
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=200_000)
    assert snapshot.effective_collateral_cents == 110_000
    assert snapshot.required_margin_cents == 100_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status is MarginStatus.WARNING


def test_liquidation_triggered_below_required_margin() -> None:
    """CRYPTO position below required margin yields LIQUIDATE with exact shortfall."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot.effective_collateral_cents == 40_000
    assert snapshot.required_margin_cents == 80_000
    assert snapshot.shortfall_cents == 40_000
    assert snapshot.status is MarginStatus.LIQUIDATE


def test_exact_integer_floor_division_and_boundary_equality() -> None:
    """TREASURY floor division and boundary equality with zero warning buffer."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    positions = (
        CollateralPosition(
            symbol="UST",
            asset_class=AssetClass.TREASURY,
            market_value_cents=10_005,
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=19_008)
    assert snapshot.effective_collateral_cents == 9_504
    assert snapshot.required_margin_cents == 9_504
    assert snapshot.shortfall_cents == 0
    assert snapshot.status is MarginStatus.HEALTHY


def test_zero_loan_and_empty_positions() -> None:
    """Empty positions and zero loan yield all zeros and HEALTHY."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    snapshot = evaluator.evaluate((), 0)
    assert snapshot.effective_collateral_cents == 0
    assert snapshot.required_margin_cents == 0
    assert snapshot.shortfall_cents == 0
    assert snapshot.status is MarginStatus.HEALTHY
