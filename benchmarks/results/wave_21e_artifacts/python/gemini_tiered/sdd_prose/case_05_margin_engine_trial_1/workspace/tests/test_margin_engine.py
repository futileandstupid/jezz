from typing import Any

import pytest
from pydantic import ValidationError

from margin_engine import (
    ASSET_CLASS_WEIGHT_BPS,
    AssetClass,
    CollateralPosition,
    MarginPolicyEvaluator,
    MarginSnapshot,
    MarginStatus,
)


def test_asset_class_and_margin_status_enums() -> None:
    assert [member.value for member in AssetClass] == [
        "cash",
        "treasury",
        "corp_bond",
        "equity",
        "crypto",
    ]
    assert [member.value for member in MarginStatus] == [
        "healthy",
        "warning",
        "liquidate",
    ]


def test_asset_class_weight_lookup_and_immutability() -> None:
    assert ASSET_CLASS_WEIGHT_BPS == {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
    with pytest.raises(TypeError):
        ASSET_CLASS_WEIGHT_BPS[AssetClass.CASH] = 9_999  # type: ignore[index]


def test_collateral_position_validation() -> None:
    zero_pos = CollateralPosition(
        symbol="USD",
        asset_class=AssetClass.CASH,
        market_value_cents=0,
    )
    assert zero_pos.market_value_cents == 0

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=-1,
        )

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=100,
            extra_field="x",  # type: ignore[call-arg]
        )


def test_margin_snapshot_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        MarginSnapshot(
            effective_collateral_cents=100,
            required_margin_cents=50,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
            unexpected=123,  # type: ignore[call-arg]
        )


def test_evaluator_valid_boundary_configuration() -> None:
    default_eval = MarginPolicyEvaluator(maintenance_bps=1)
    assert default_eval.maintenance_bps == 1
    assert default_eval.warning_buffer_bps == 0

    max_eval = MarginPolicyEvaluator(maintenance_bps=10_000, warning_buffer_bps=10_000)
    assert max_eval.maintenance_bps == 10_000
    assert max_eval.warning_buffer_bps == 10_000


@pytest.mark.parametrize(
    "bad_maintenance",
    [0, -1, 10_001, True, False, 5000.0, "5000", None],
)
def test_evaluator_rejects_invalid_maintenance_bps(bad_maintenance: Any) -> None:
    with pytest.raises(ValueError, match="maintenance_bps"):
        MarginPolicyEvaluator(maintenance_bps=bad_maintenance)


@pytest.mark.parametrize(
    "bad_warning",
    [-1, 10_001, True, False, 500.0, "500", None],
)
def test_evaluator_rejects_invalid_warning_buffer_bps(bad_warning: Any) -> None:
    with pytest.raises(ValueError, match="warning_buffer_bps"):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=bad_warning)


@pytest.mark.parametrize(
    "bad_loan",
    [-1, True, False, 100.0, "100", None],
)
def test_evaluate_rejects_invalid_loan_cents(bad_loan: Any) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError, match="loan_cents"):
        evaluator.evaluate((), loan_cents=bad_loan)


def test_healthy_mixed_asset_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=20_000),
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_000),
        CollateralPosition(symbol="IGB", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=10_000),
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=10_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=80_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=48_500,
        required_margin_cents=40_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_warning_band_and_boundary_equalities() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    warning_pos = (
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=60_000),
    )
    assert evaluator.evaluate(warning_pos, loan_cents=80_000) == MarginSnapshot(
        effective_collateral_cents=42_000,
        required_margin_cents=40_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )

    boundary_eval = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
    at_required = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),
    )
    assert boundary_eval.evaluate(at_required, loan_cents=100_000) == MarginSnapshot(
        effective_collateral_cents=50_000,
        required_margin_cents=50_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )

    at_warning = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=55_000),
    )
    assert boundary_eval.evaluate(at_warning, loan_cents=100_000) == MarginSnapshot(
        effective_collateral_cents=55_000,
        required_margin_cents=50_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_zero_warning_buffer_skips_warning_state() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot.status == MarginStatus.HEALTHY
    assert snapshot.shortfall_cents == 0


def test_liquidation_shortfall() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=7_500, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=100_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=40_000,
        required_margin_cents=75_000,
        shortfall_cents=35_000,
        status=MarginStatus.LIQUIDATE,
    )


def test_per_position_floor_division_truncation() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=0)
    positions = (
        CollateralPosition(symbol="UST1", asset_class=AssetClass.TREASURY, market_value_cents=101),
        CollateralPosition(symbol="UST2", asset_class=AssetClass.TREASURY, market_value_cents=101),
    )
    snapshot = evaluator.evaluate(positions, loan_cents=101)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=190,
        required_margin_cents=33,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_empty_positions_with_zero_and_positive_loan() -> None:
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
