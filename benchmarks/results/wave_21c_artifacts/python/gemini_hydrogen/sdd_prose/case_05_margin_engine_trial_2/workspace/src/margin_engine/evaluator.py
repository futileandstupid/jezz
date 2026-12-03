"""Margin policy evaluator using exact integer basis-point arithmetic."""

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000

ASSET_CLASS_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


def _validate_int_range(value: int, name: str, min_val: int, max_val: int) -> int:
    """Ensure value is an int (not bool) within [min_val, max_val]."""
    if isinstance(value, bool) or not isinstance(value, int) or not (min_val <= value <= max_val):
        raise ValueError(f"{name} must be an integer in [{min_val}, {max_val}], got {value!r}")
    return value


class MarginPolicyEvaluator:
    """Evaluates collateralized margin health against maintenance and warning thresholds."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        """Initialize evaluator with maintenance and optional warning buffer in basis points."""
        self.maintenance_bps: int = _validate_int_range(
            maintenance_bps, "maintenance_bps", 1, BPS_DENOMINATOR
        )
        self.warning_buffer_bps: int = _validate_int_range(
            warning_buffer_bps, "warning_buffer_bps", 0, BPS_DENOMINATOR
        )

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Evaluate collateral positions against loan_cents using floor integer division."""
        if isinstance(loan_cents, bool) or not isinstance(loan_cents, int) or loan_cents < 0:
            raise ValueError(f"loan_cents must be a non-negative integer, got {loan_cents!r}")

        effective_collateral_cents: int = sum(
            (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class])
            // BPS_DENOMINATOR
            for position in positions
        )
        required_margin_cents: int = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
        warn_threshold_cents: int = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // BPS_DENOMINATOR
        shortfall_cents: int = max(0, required_margin_cents - effective_collateral_cents)

        if effective_collateral_cents < required_margin_cents:
            status = MarginStatus.LIQUIDATE
        elif effective_collateral_cents < warn_threshold_cents:
            status = MarginStatus.WARNING
        else:
            status = MarginStatus.HEALTHY

        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
