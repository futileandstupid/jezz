"""Unit and acceptance tests for the margin_engine package."""

import pytest
from pydantic import ValidationError

from margin_engine import (
    AssetClass,
    CollateralPosition,
    MarginPolicyEvaluator,
    MarginSnapshot,
    MarginStatus,
)


class TestContracts:
    """Tests for data contracts in margin_engine.contracts."""

    def test_asset_class_members_and_values(self) -> None:
        assert list(AssetClass) == [
            AssetClass.CASH,
            AssetClass.TREASURY,
            AssetClass.CORP_BOND,
            AssetClass.EQUITY,
            AssetClass.CRYPTO,
        ]
        assert AssetClass.CASH.value == "cash"
        assert AssetClass.TREASURY.value == "treasury"
        assert AssetClass.CORP_BOND.value == "corp_bond"
        assert AssetClass.EQUITY.value == "equity"
        assert AssetClass.CRYPTO.value == "crypto"

    def test_margin_status_members_and_values(self) -> None:
        assert list(MarginStatus) == [
            MarginStatus.HEALTHY,
            MarginStatus.WARNING,
            MarginStatus.LIQUIDATE,
        ]
        assert MarginStatus.HEALTHY.value == "healthy"
        assert MarginStatus.WARNING.value == "warning"
        assert MarginStatus.LIQUIDATE.value == "liquidate"

    def test_valid_collateral_position_including_zero_value(self) -> None:
        pos = CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=0,
        )
        assert pos.symbol == "USD"
        assert pos.asset_class is AssetClass.CASH
        assert pos.market_value_cents == 0

    def test_collateral_position_rejects_negative_and_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            CollateralPosition(
                symbol="AAPL",
                asset_class=AssetClass.EQUITY,
                market_value_cents=-1,
            )

        with pytest.raises(ValidationError):
            CollateralPosition(
                symbol="AAPL",
                asset_class="unknown_class",
                market_value_cents=100,
            )

        with pytest.raises(ValidationError):
            CollateralPosition(
                symbol="AAPL",
                asset_class=AssetClass.EQUITY,
                market_value_cents=100,
                unexpected=True,  # type: ignore[call-arg]
            )

    def test_margin_snapshot_valid_and_rejects_extra_fields(self) -> None:
        snap = MarginSnapshot(
            effective_collateral_cents=10_000,
            required_margin_cents=5_000,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
        )
        assert snap.status is MarginStatus.HEALTHY

        with pytest.raises(ValidationError):
            MarginSnapshot(
                effective_collateral_cents=0,
                required_margin_cents=0,
                shortfall_cents=0,
                status=MarginStatus.HEALTHY,
                extra_field=1,  # type: ignore[call-arg]
            )


class TestEvaluatorInitValidation:
    """Tests for MarginPolicyEvaluator initialization and validation."""

    def test_valid_boundary_parameters_and_default_warning_buffer(self) -> None:
        evaluator_min = MarginPolicyEvaluator(maintenance_bps=1)
        snapshot = evaluator_min.evaluate((), loan_cents=10_000)
        assert snapshot.required_margin_cents == 1
        assert snapshot.status is MarginStatus.LIQUIDATE

        evaluator_max = MarginPolicyEvaluator(
            maintenance_bps=10_000,
            warning_buffer_bps=10_000,
        )
        snap_max = evaluator_max.evaluate(
            (
                CollateralPosition(
                    symbol="USD",
                    asset_class=AssetClass.CASH,
                    market_value_cents=10_000,
                ),
            ),
            loan_cents=10_000,
        )
        # req = 10_000, warn = 20_000 -> eff == 10_000 is WARNING
        assert snap_max.status is MarginStatus.WARNING

    @pytest.mark.parametrize("bad_maint", [0, -1, 10_001, True, False, 5000.0, "5000"])
    def test_invalid_maintenance_bps_raises_value_error(self, bad_maint: object) -> None:
        with pytest.raises(ValueError):
            MarginPolicyEvaluator(maintenance_bps=bad_maint)  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad_buf", [-1, 10_001, True, False, 0.0, "0"])
    def test_invalid_warning_buffer_bps_raises_value_error(self, bad_buf: object) -> None:
        with pytest.raises(ValueError):
            MarginPolicyEvaluator(
                maintenance_bps=5_000,
                warning_buffer_bps=bad_buf,  # type: ignore[arg-type]
            )


class TestEvaluatorScenarios:
    """Acceptance and edge-case tests for MarginPolicyEvaluator.evaluate."""

    def test_mixed_portfolio_healthy(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        positions = (
            CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000),
            CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_000),
            CollateralPosition(symbol="LQD", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),
            CollateralPosition(symbol="SPY", asset_class=AssetClass.EQUITY, market_value_cents=10_000),
            CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=10_000),
        )
        snapshot = evaluator.evaluate(positions, loan_cents=50_000)
        assert snapshot.effective_collateral_cents == 38_500
        assert snapshot.required_margin_cents == 25_000
        assert snapshot.shortfall_cents == 0
        assert snapshot.status is MarginStatus.HEALTHY

    def test_warning_band(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        positions = (
            CollateralPosition(symbol="SPY", asset_class=AssetClass.EQUITY, market_value_cents=40_000),
        )
        snapshot = evaluator.evaluate(positions, loan_cents=50_000)
        assert snapshot.effective_collateral_cents == 28_000
        assert snapshot.required_margin_cents == 25_000
        assert snapshot.shortfall_cents == 0
        assert snapshot.status is MarginStatus.WARNING

    def test_liquidate_with_exact_shortfall(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        positions = (
            CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=50_000),
        )
        snapshot = evaluator.evaluate(positions, loan_cents=50_000)
        assert snapshot.effective_collateral_cents == 20_000
        assert snapshot.required_margin_cents == 25_000
        assert snapshot.shortfall_cents == 5_000
        assert snapshot.status is MarginStatus.LIQUIDATE

    def test_boundary_equality_at_required_and_warning_thresholds(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        # loan = 20_000 -> req = 10_000, warn = 12_000
        at_req = evaluator.evaluate(
            (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000),),
            loan_cents=20_000,
        )
        assert at_req.status is MarginStatus.WARNING
        assert at_req.shortfall_cents == 0

        at_warn = evaluator.evaluate(
            (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=12_000),),
            loan_cents=20_000,
        )
        assert at_warn.status is MarginStatus.HEALTHY
        assert at_warn.shortfall_cents == 0

        below_req = evaluator.evaluate(
            (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=9_999),),
            loan_cents=20_000,
        )
        assert below_req.status is MarginStatus.LIQUIDATE
        assert below_req.shortfall_cents == 1

    def test_default_warning_buffer_zero_eliminates_warning_band(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
        at_req = evaluator.evaluate(
            (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000),),
            loan_cents=20_000,
        )
        assert at_req.status is MarginStatus.HEALTHY
        assert at_req.shortfall_cents == 0

        below_req = evaluator.evaluate(
            (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=9_999),),
            loan_cents=20_000,
        )
        assert below_req.status is MarginStatus.LIQUIDATE
        assert below_req.shortfall_cents == 1

    def test_per_position_integer_floor_truncation(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=0)
        positions = (
            CollateralPosition(symbol="UST1", asset_class=AssetClass.TREASURY, market_value_cents=1),
            CollateralPosition(symbol="UST2", asset_class=AssetClass.TREASURY, market_value_cents=1),
        )
        snapshot = evaluator.evaluate(positions, loan_cents=100)
        assert snapshot.effective_collateral_cents == 0
        assert snapshot.required_margin_cents == 33
        assert snapshot.shortfall_cents == 33
        assert snapshot.status is MarginStatus.LIQUIDATE

    def test_empty_positions_and_zero_loan(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
        snapshot = evaluator.evaluate((), loan_cents=0)
        assert snapshot.effective_collateral_cents == 0
        assert snapshot.required_margin_cents == 0
        assert snapshot.shortfall_cents == 0
        assert snapshot.status is MarginStatus.HEALTHY

    def test_empty_positions_with_positive_loan(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
        snapshot = evaluator.evaluate((), loan_cents=10_000)
        assert snapshot.effective_collateral_cents == 0
        assert snapshot.required_margin_cents == 5_000
        assert snapshot.shortfall_cents == 5_000
        assert snapshot.status is MarginStatus.LIQUIDATE

    @pytest.mark.parametrize("bad_loan", [-1, True, False, 100.0, "100"])
    def test_invalid_loan_cents_raises_value_error(self, bad_loan: object) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
        with pytest.raises(ValueError):
            evaluator.evaluate((), loan_cents=bad_loan)  # type: ignore[arg-type]

    def test_large_monetary_values_exact_integer_arithmetic(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        large_val = 10**18 + 7
        positions = (
            CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=large_val),
        )
        snapshot = evaluator.evaluate(positions, loan_cents=large_val)
        expected_eff = (large_val * 9_500) // 10_000
        expected_req = (large_val * 5_000) // 10_000
        assert snapshot.effective_collateral_cents == expected_eff
        assert snapshot.required_margin_cents == expected_req
        assert snapshot.shortfall_cents == 0
        assert snapshot.status is MarginStatus.HEALTHY
