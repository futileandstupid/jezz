import pytest
from pydantic import ValidationError

from margin_engine import (
    AssetClass,
    CollateralPosition,
    MarginPolicyEvaluator,
    MarginSnapshot,
    MarginStatus,
)


def test_multi_asset_healthy_portfolio() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000
        ),
        CollateralPosition(
            symbol="UST10Y",
            asset_class=AssetClass.TREASURY,
            market_value_cents=100_000,
        ),
        CollateralPosition(
            symbol="ACME5Y",
            asset_class=AssetClass.CORP_BOND,
            market_value_cents=100_000,
        ),
        CollateralPosition(
            symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000
        ),
        CollateralPosition(
            symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=400_000)

    assert snapshot == MarginSnapshot(
        effective_collateral_cents=385_000,
        required_margin_cents=320_000,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_large_integer_arithmetic_no_float_precision_loss() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=10_000)
    large_value = 10**18 + 1
    positions = (
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=large_value
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=large_value)

    assert snapshot.effective_collateral_cents == large_value
    assert snapshot.required_margin_cents == large_value
    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_warning_band_strictly_between_thresholds() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=120_000
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot == MarginSnapshot(
        effective_collateral_cents=84_000,
        required_margin_cents=80_000,
        shortfall_cents=0,
        status=MarginStatus.WARNING,
    )


def test_exact_required_margin_with_positive_warning_buffer_is_warning() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=80_000
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.WARNING


def test_exact_warning_threshold_is_healthy() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=85_000
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_liquidate_state_with_positive_shortfall() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
    positions = (
        CollateralPosition(
            symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot == MarginSnapshot(
        effective_collateral_cents=40_000,
        required_margin_cents=80_000,
        shortfall_cents=40_000,
        status=MarginStatus.LIQUIDATE,
    )


@pytest.mark.parametrize("warning_buffer_bps", [None, 0])
def test_zero_warning_buffer_eliminates_warning_band(
    warning_buffer_bps: int | None,
) -> None:
    evaluator = (
        MarginPolicyEvaluator(maintenance_bps=5_000)
        if warning_buffer_bps is None
        else MarginPolicyEvaluator(
            maintenance_bps=5_000, warning_buffer_bps=warning_buffer_bps
        )
    )
    positions = (
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=100_000)

    assert snapshot.shortfall_cents == 0
    assert snapshot.status == MarginStatus.HEALTHY


def test_per_position_integer_floor_truncation() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=10_000)
    positions = (
        CollateralPosition(
            symbol="UST1", asset_class=AssetClass.TREASURY, market_value_cents=1
        ),
        CollateralPosition(
            symbol="UST2", asset_class=AssetClass.TREASURY, market_value_cents=1
        ),
    )

    snapshot = evaluator.evaluate(positions, loan_cents=0)

    assert snapshot == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )


def test_empty_positions_zero_and_nonzero_loan() -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)

    healthy_snapshot = evaluator.evaluate((), loan_cents=0)
    assert healthy_snapshot == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=0,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )

    liquidate_snapshot = evaluator.evaluate((), loan_cents=10_000)
    assert liquidate_snapshot == MarginSnapshot(
        effective_collateral_cents=0,
        required_margin_cents=5_000,
        shortfall_cents=5_000,
        status=MarginStatus.LIQUIDATE,
    )


@pytest.mark.parametrize("maintenance_bps", [0, -1, 10_001, True, False])
def test_invalid_maintenance_bps_raises_value_error(
    maintenance_bps: int,
) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(maintenance_bps=maintenance_bps)


@pytest.mark.parametrize("warning_buffer_bps", [-1, 10_001, True, False])
def test_invalid_warning_buffer_bps_raises_value_error(
    warning_buffer_bps: int,
) -> None:
    with pytest.raises(ValueError):
        MarginPolicyEvaluator(
            maintenance_bps=5_000, warning_buffer_bps=warning_buffer_bps
        )


@pytest.mark.parametrize("loan_cents", [-1, -100, True, False])
def test_invalid_loan_cents_raises_value_error(loan_cents: int) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(ValueError):
        evaluator.evaluate((), loan_cents=loan_cents)


def test_collateral_position_schema_containment_and_immutability() -> None:
    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-100
        )

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=100,
            unknown_field=1,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class="invalid_asset",  # type: ignore[arg-type]
            market_value_cents=100,
        )

    position = CollateralPosition(
        symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100
    )
    with pytest.raises(ValidationError):
        position.market_value_cents = 200


def test_margin_snapshot_schema_containment_and_immutability() -> None:
    with pytest.raises(ValidationError):
        MarginSnapshot(
            effective_collateral_cents=100,
            required_margin_cents=50,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
            extra_field="bad",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        MarginSnapshot(
            effective_collateral_cents=100,
            required_margin_cents=50,
            shortfall_cents=0,
            status="unknown",  # type: ignore[arg-type]
        )

    snapshot = MarginSnapshot(
        effective_collateral_cents=100,
        required_margin_cents=50,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )
    with pytest.raises(ValidationError):
        snapshot.shortfall_cents = 10
