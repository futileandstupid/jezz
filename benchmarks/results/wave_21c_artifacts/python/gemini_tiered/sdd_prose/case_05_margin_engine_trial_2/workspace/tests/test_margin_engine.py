"""Unit tests for the Margin Policy Engine."""

from typing import Any

import pytest
from pydantic import ValidationError

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import ASSET_CLASS_WEIGHT_BPS, MarginPolicyEvaluator


def test_enum_members_and_values() -> None:
    """Verify AssetClass and MarginStatus members and string values."""
    assert {m.name: m.value for m in AssetClass} == {
        "CASH": "cash",
        "TREASURY": "treasury",
        "CORP_BOND": "corp_bond",
        "EQUITY": "equity",
        "CRYPTO": "crypto",
    }
    assert {m.name: m.value for m in MarginStatus} == {
        "HEALTHY": "healthy",
        "WARNING": "warning",
        "LIQUIDATE": "liquidate",
    }


def test_collateral_position_validation() -> None:
    """Verify CollateralPosition accepts zero/positive cents and rejects negative or extra fields."""
    zero_pos = CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=0)
    assert zero_pos.market_value_cents == 0

    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)

    with pytest.raises(ValidationError):
        CollateralPosition.model_validate(
            {"symbol": "USD", "asset_class": "cash", "market_value_cents": 100, "unexpected": 1}
        )

    with pytest.raises(ValidationError):
        CollateralPosition.model_validate(
            {"symbol": "USD", "asset_class": "unknown", "market_value_cents": 100}
        )


def test_margin_snapshot_forbids_extra_fields() -> None:
    """Verify MarginSnapshot rejects unexpected extra fields."""
    with pytest.raises(ValidationError):
        MarginSnapshot.model_validate(
            {
                "effective_collateral_cents": 100,
                "required_margin_cents": 50,
                "shortfall_cents": 0,
                "status": "healthy",
                "extra_field": 123,
            }
        )


@pytest.mark.parametrize(
    ("asset_class", "expected_bps"),
    [
        (AssetClass.CASH, 10_000),
        (AssetClass.TREASURY, 9_500),
        (AssetClass.CORP_BOND, 8_000),
        (AssetClass.EQUITY, 7_000),
        (AssetClass.CRYPTO, 4_000),
    ],
)
def test_asset_class_haircut_weights(asset_class: AssetClass, expected_bps: int) -> None:
    """Verify each asset class applies its exact basis-point collateral weight."""
    assert ASSET_CLASS_WEIGHT_BPS[asset_class] == expected_bps
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    snapshot = evaluator.evaluate(
        positions=(CollateralPosition(symbol="SYM", asset_class=asset_class, market_value_cents=10_000),),
        loan_cents=0,
    )
    assert snapshot.effective_collateral_cents == expected_bps


def test_healthy_multi_asset_portfolio() -> None:
    """Acceptance scenario: healthy multi-asset collateral portfolio."""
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


def test_warning_zone_portfolio() -> None:
    """Acceptance scenario: warning zone between maintenance and warning threshold."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_500)
    positions = (
        CollateralPosition(symbol="UST10Y", asset_class=AssetClass.TREASURY, market_value_cents=100_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=160_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=95_000,
        required_margin_cents=80_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )


def test_liquidation_zone_with_shortfall() -> None:
    """Acceptance scenario: liquidation zone with positive shortfall."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000),
        CollateralPosition(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=25_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=60_000,
        required_margin_cents=80_000,
        shortfall_cents=20_000,
        status=MarginStatus.LIQUIDATE,
    )


def test_exact_integer_floor_division_per_position() -> None:
    """Acceptance scenario: per-position integer floor truncation."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    positions = (
        CollateralPosition(symbol="T1", asset_class=AssetClass.TREASURY, market_value_cents=1),
        CollateralPosition(symbol="T2", asset_class=AssetClass.TREASURY, market_value_cents=1),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=1)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_boundary_equalities() -> None:
    """Acceptance scenario: boundary equalities at required and warning thresholds."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)

    at_req = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),),
        loan_cents=100_000,
    )
    assert at_req.shortfall_cents == 0
    assert at_req.status == MarginStatus.WARNING

    at_warn = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=60_000),),
        loan_cents=100_000,
    )
    assert at_warn.shortfall_cents == 0
    assert at_warn.status == MarginStatus.HEALTHY

    no_buffer_evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    at_req_no_buffer = no_buffer_evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),),
        loan_cents=100_000,
    )
    assert at_req_no_buffer.shortfall_cents == 0
    assert at_req_no_buffer.status == MarginStatus.HEALTHY


def test_empty_portfolio_zero_vs_positive_loan() -> None:
    """Acceptance scenario: empty portfolio with zero vs positive loan."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)

    zero_loan = evaluator.evaluate((), loan_cents=0)
    assert zero_loan == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )

    pos_loan = evaluator.evaluate((), loan_cents=10_000)
    assert pos_loan == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=5_000,
        shortfall_cents=5_000,
        status=MarginStatus.LIQUIDATE,
    )


def test_large_arbitrary_precision_integers() -> None:
    """Verify exact integer arithmetic for values exceeding 53-bit float precision."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    large_val = 10**20 + 1
    snapshot = evaluator.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=large_val),),
        loan_cents=2 * large_val,
    )
    assert snapshot.effective_collateral_cents == large_val
    assert snapshot.required_margin_cents == large_val
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.WARNING


@pytest.mark.parametrize("bad_maintenance", [0, -1, 10_001, True, False, 5000.0, "5000"])
def test_invalid_maintenance_bps_rejected(bad_maintenance: Any) -> None:
    """Reject out-of-range, boolean, or non-integer maintenance_bps."""
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=bad_maintenance)


@pytest.mark.parametrize("bad_buffer", [-1, 10_001, True, False, 500.0, "500"])
def test_invalid_warning_buffer_bps_rejected(bad_buffer: Any) -> None:
    """Reject out-of-range, boolean, or non-integer warning_buffer_bps."""
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=bad_buffer)


@pytest.mark.parametrize("bad_loan", [-1, True, False, 100.5, "100"])
def test_invalid_loan_cents_rejected(bad_loan: Any) -> None:
    """Reject negative, boolean, or non-integer loan_cents."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError):
        evaluator.evaluate((), loan_cents=bad_loan)
