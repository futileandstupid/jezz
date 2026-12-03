"""Unit and boundary tests for the margin_engine package."""

from typing import Any

import pytest
from pydantic import ValidationError

from margin_engine import (
    BPS_DENOMINATOR,
    COLLATERAL_WEIGHT_BPS,
    AssetClass,
    CollateralPosition,
    MarginPolicyEvaluator,
    MarginSnapshot,
    MarginStatus,
)


class TestContracts:
    def test_asset_class_members(self) -> None:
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

    def test_margin_status_members(self) -> None:
        assert list(MarginStatus) == [
            MarginStatus.HEALTHY,
            MarginStatus.WARNING,
            MarginStatus.LIQUIDATE,
        ]
        assert MarginStatus.HEALTHY.value == "healthy"
        assert MarginStatus.WARNING.value == "warning"
        assert MarginStatus.LIQUIDATE.value == "liquidate"

    def test_collateral_weight_lookup_table(self) -> None:
        assert BPS_DENOMINATOR == 10_000
        assert COLLATERAL_WEIGHT_BPS == {
            AssetClass.CASH: 10_000,
            AssetClass.TREASURY: 9_500,
            AssetClass.CORP_BOND: 8_000,
            AssetClass.EQUITY: 7_000,
            AssetClass.CRYPTO: 4_000,
        }

    def test_collateral_position_valid_including_zero(self) -> None:
        pos = CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=0,
        )
        assert pos.symbol == "USD"
        assert pos.asset_class is AssetClass.CASH
        assert pos.market_value_cents == 0

    @pytest.mark.parametrize(
        "payload",
        [
            {"symbol": "USD", "asset_class": "cash", "market_value_cents": -1},
            {"symbol": "USD", "asset_class": "real_estate", "market_value_cents": 100},
            {"symbol": "USD", "asset_class": "cash", "market_value_cents": "not_an_int"},
            {"symbol": "USD", "asset_class": "cash", "market_value_cents": 100, "extra": 1},
            {"asset_class": "cash", "market_value_cents": 100},
        ],
    )
    def test_collateral_position_rejects_invalid_payloads(self, payload: dict[str, Any]) -> None:
        with pytest.raises(ValidationError):
            CollateralPosition.model_validate(payload)

    def test_margin_snapshot_valid_and_rejects_invalid(self) -> None:
        snap = MarginSnapshot(
            effective_collateral_cents=10_000,
            required_margin_cents=5_000,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
        )
        assert snap.status is MarginStatus.HEALTHY

        with pytest.raises(ValidationError):
            MarginSnapshot.model_validate(
                {
                    "effective_collateral_cents": 10_000,
                    "required_margin_cents": 5_000,
                    "shortfall_cents": 0,
                    "status": "healthy",
                    "unexpected": True,
                }
            )

        with pytest.raises(ValidationError):
            MarginSnapshot.model_validate(
                {
                    "effective_collateral_cents": 10_000,
                    "required_margin_cents": 5_000,
                    "shortfall_cents": 0,
                    "status": "unknown_status",
                }
            )


class TestPolicyInitializationAndValidation:
    @pytest.mark.parametrize("maintenance_bps", [1, 5_000, 10_000])
    @pytest.mark.parametrize("warning_buffer_bps", [0, 500, 10_000])
    def test_valid_policy_bounds(self, maintenance_bps: int, warning_buffer_bps: int) -> None:
        evaluator = MarginPolicyEvaluator(
            maintenance_bps=maintenance_bps,
            warning_buffer_bps=warning_buffer_bps,
        )
        snap = evaluator.evaluate((), loan_cents=0)
        assert snap.status is MarginStatus.HEALTHY

    def test_default_warning_buffer_is_zero(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
        pos = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=5_000),)
        snap = evaluator.evaluate(pos, loan_cents=10_000)
        assert snap.status is MarginStatus.HEALTHY
        assert snap.shortfall_cents == 0

    @pytest.mark.parametrize("bad_maintenance", [0, -1, 10_001, True, False, 5000.0, "5000"])
    def test_invalid_maintenance_bps_raises_value_error(self, bad_maintenance: Any) -> None:
        with pytest.raises(ValueError, match="maintenance_bps"):
            MarginPolicyEvaluator(maintenance_bps=bad_maintenance)

    @pytest.mark.parametrize("bad_buffer", [-1, 10_001, True, False, 100.0, "100"])
    def test_invalid_warning_buffer_bps_raises_value_error(self, bad_buffer: Any) -> None:
        with pytest.raises(ValueError, match="warning_buffer_bps"):
            MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=bad_buffer)

    @pytest.mark.parametrize("bad_loan", [-1, -10_000, True, False, 100.0, "100"])
    def test_invalid_loan_cents_raises_value_error(self, bad_loan: Any) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
        with pytest.raises(ValueError, match="loan_cents"):
            evaluator.evaluate((), loan_cents=bad_loan)


class TestAcceptanceScenarios:
    def test_healthy_portfolio_mixed_asset_classes(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        positions = (
            CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000),
            CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=10_000),
        )
        snap = evaluator.evaluate(positions, loan_cents=20_000)
        assert snap.effective_collateral_cents == 17_000
        assert snap.required_margin_cents == 10_000
        assert snap.shortfall_cents == 0
        assert snap.status is MarginStatus.HEALTHY

    def test_warning_band_triggers(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=2_000)
        positions = (
            CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=15_000),
        )
        snap = evaluator.evaluate(positions, loan_cents=10_000)
        assert snap.effective_collateral_cents == 6_000
        assert snap.required_margin_cents == 5_000
        assert snap.shortfall_cents == 0
        assert snap.status is MarginStatus.WARNING

    def test_liquidation_with_exact_shortfall(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)
        positions = (
            CollateralPosition(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),
        )
        snap = evaluator.evaluate(positions, loan_cents=12_500)
        assert snap.effective_collateral_cents == 8_000
        assert snap.required_margin_cents == 10_000
        assert snap.shortfall_cents == 2_000
        assert snap.status is MarginStatus.LIQUIDATE

    def test_exact_boundary_equality_at_required_and_warning_thresholds(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)

        at_required = (
            CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=5_000),
        )
        snap_req = evaluator.evaluate(at_required, loan_cents=10_000)
        assert snap_req.shortfall_cents == 0
        assert snap_req.status is MarginStatus.WARNING

        at_warning = (
            CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=6_000),
        )
        snap_warn = evaluator.evaluate(at_warning, loan_cents=10_000)
        assert snap_warn.shortfall_cents == 0
        assert snap_warn.status is MarginStatus.HEALTHY

    def test_zero_warning_buffer_eliminates_warning_band(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
        positions = (
            CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=5_000),
        )
        snap = evaluator.evaluate(positions, loan_cents=10_000)
        assert snap.shortfall_cents == 0
        assert snap.status is MarginStatus.HEALTHY

    def test_empty_positions_and_zero_loan(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        snap = evaluator.evaluate((), loan_cents=0)
        assert snap.effective_collateral_cents == 0
        assert snap.required_margin_cents == 0
        assert snap.shortfall_cents == 0
        assert snap.status is MarginStatus.HEALTHY

    def test_per_position_integer_floor_truncation(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
        positions = (
            CollateralPosition(symbol="UST1", asset_class=AssetClass.TREASURY, market_value_cents=1),
            CollateralPosition(symbol="UST2", asset_class=AssetClass.TREASURY, market_value_cents=1),
        )
        snap = evaluator.evaluate(positions, loan_cents=1)
        assert snap.effective_collateral_cents == 0
        assert snap.required_margin_cents == 0
        assert snap.shortfall_cents == 0
        assert snap.status is MarginStatus.HEALTHY


class TestEdgeCasesAndIntegerPrecision:
    @pytest.mark.parametrize(
        ("asset_class", "expected_effective"),
        [
            (AssetClass.CASH, 10_000),
            (AssetClass.TREASURY, 9_500),
            (AssetClass.CORP_BOND, 8_000),
            (AssetClass.EQUITY, 7_000),
            (AssetClass.CRYPTO, 4_000),
        ],
    )
    def test_individual_asset_class_weights(self, asset_class: AssetClass, expected_effective: int) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
        positions = (
            CollateralPosition(symbol="TEST", asset_class=asset_class, market_value_cents=10_000),
        )
        snap = evaluator.evaluate(positions, loan_cents=10_000)
        assert snap.effective_collateral_cents == expected_effective

    def test_combined_bps_exceeding_10000(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=10_000, warning_buffer_bps=10_000)
        # loan=10_000 -> required=10_000, warning=20_000
        pos = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=15_000),)
        snap = evaluator.evaluate(pos, loan_cents=10_000)
        assert snap.effective_collateral_cents == 15_000
        assert snap.required_margin_cents == 10_000
        assert snap.shortfall_cents == 0
        assert snap.status is MarginStatus.WARNING

    def test_large_integer_precision_beyond_float53(self) -> None:
        evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
        large_value = 10**18 + 10_000  # Exceeds 2^53 (~9e15)
        positions = (
            CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=large_value),
        )
        snap = evaluator.evaluate(positions, loan_cents=large_value)
        assert snap.effective_collateral_cents == large_value
        assert snap.required_margin_cents == (large_value * 5_000) // 10_000
        assert snap.shortfall_cents == 0
        assert snap.status is MarginStatus.HEALTHY
        assert type(snap.effective_collateral_cents) is int
        assert type(snap.required_margin_cents) is int
        assert type(snap.shortfall_cents) is int
