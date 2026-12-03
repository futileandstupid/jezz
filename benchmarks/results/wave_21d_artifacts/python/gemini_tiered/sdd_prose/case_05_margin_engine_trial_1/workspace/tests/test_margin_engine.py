import pytest
from pydantic import ValidationError

from margin_engine import (
    AssetClass,
    CollateralPosition,
    MarginPolicyEvaluator,
    MarginSnapshot,
    MarginStatus,
)


def test_enum_members() -> None:
    assert [(member.name, member.value) for member in AssetClass] == [
        ("CASH", "cash"),
        ("TREASURY", "treasury"),
        ("CORP_BOND", "corp_bond"),
        ("EQUITY", "equity"),
        ("CRYPTO", "crypto"),
    ]
    assert [(member.name, member.value) for member in MarginStatus] == [
        ("HEALTHY", "healthy"),
        ("WARNING", "warning"),
        ("LIQUIDATE", "liquidate"),
    ]


def test_collateral_position_validation() -> None:
    pos = CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=0)
    assert pos.market_value_cents == 0

    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-100)

    with pytest.raises(ValidationError):
        CollateralPosition.model_validate(
            {
                "symbol": "USD",
                "asset_class": "cash",
                "market_value_cents": 100,
                "unexpected": 1,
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


def test_margin_snapshot_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        MarginSnapshot.model_validate(
            {
                "effective_collateral_cents": 100,
                "required_margin_cents": 50,
                "shortfall_cents": 0,
                "status": "healthy",
                "extra_field": "bad",
            }
        )


def test_evaluator_config_valid_boundaries() -> None:
    MarginPolicyEvaluator(maintenance_bps=1, warning_buffer_bps=0)
    MarginPolicyEvaluator(maintenance_bps=10_000, warning_buffer_bps=10_000)
    MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=3_000)


@pytest.mark.parametrize("invalid_maintenance", [0, -1, 10_001, True, False])
def test_evaluator_rejects_invalid_maintenance_bps(invalid_maintenance: int | bool) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=invalid_maintenance)


@pytest.mark.parametrize("invalid_buffer", [-1, 10_001, True, False])
def test_evaluator_rejects_invalid_warning_buffer_bps(invalid_buffer: int | bool) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=invalid_buffer)


def test_evaluate_healthy_all_asset_classes() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000),
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_000),
        CollateralPosition(symbol="IGB", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=10_000),
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=10_000),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=50_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=38_500,
        required_margin_cents=25_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_evaluate_warning_band() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=27_500),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=50_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=27_500,
        required_margin_cents=25_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )


def test_evaluate_liquidate_with_shortfall() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=50_000),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=50_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=20_000,
        required_margin_cents=25_000,
        shortfall_cents=5_000,
        status=MarginStatus.LIQUIDATE,
    )


def test_evaluate_exact_boundaries() -> None:
    no_buffer = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    pos_at_req = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=25_000),
    )
    assert no_buffer.evaluate(positions=pos_at_req, loan_cents=50_000) == MarginSnapshot(
        effective_collateral_cents=25_000,
        required_margin_cents=25_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )

    with_buffer = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
    assert with_buffer.evaluate(positions=pos_at_req, loan_cents=50_000) == MarginSnapshot(
        effective_collateral_cents=25_000,
        required_margin_cents=25_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )

    pos_at_warn = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=27_500),
    )
    assert with_buffer.evaluate(positions=pos_at_warn, loan_cents=50_000) == MarginSnapshot(
        effective_collateral_cents=27_500,
        required_margin_cents=25_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )

    pos_one_below_req = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=24_999),
    )
    assert with_buffer.evaluate(positions=pos_one_below_req, loan_cents=50_000) == MarginSnapshot(
        effective_collateral_cents=24_999,
        required_margin_cents=25_000,
        shortfall_cents=1,
        status=MarginStatus.LIQUIDATE,
    )


def test_per_position_integer_floor_truncation() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    positions = (
        CollateralPosition(symbol="UST1", asset_class=AssetClass.TREASURY, market_value_cents=1),
        CollateralPosition(symbol="UST2", asset_class=AssetClass.TREASURY, market_value_cents=1),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=0)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_zero_loan_empty_positions() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    snapshot = evaluator.evaluate(positions=(), loan_cents=0)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_combined_maintenance_and_warning_above_10000_bps() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=3_000)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_500),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=10_000)
    assert snapshot == MarginSnapshot(
        effective_collateral_cents=10_500,
        required_margin_cents=8_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )


@pytest.mark.parametrize("invalid_loan", [-1, True, False])
def test_evaluate_rejects_invalid_loan_cents(invalid_loan: int | bool) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError):
        evaluator.evaluate(positions=(), loan_cents=invalid_loan)


def test_large_integer_precision_beyond_float() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    large_val = 10**18 + 3
    positions = (
        CollateralPosition(
            symbol="UST",
            asset_class=AssetClass.TREASURY,
            market_value_cents=large_val,
        ),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=10**18 + 1)
    expected_eff = (large_val * 9_500) // 10_000
    expected_req = ((10**18 + 1) * 5_000) // 10_000
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY
