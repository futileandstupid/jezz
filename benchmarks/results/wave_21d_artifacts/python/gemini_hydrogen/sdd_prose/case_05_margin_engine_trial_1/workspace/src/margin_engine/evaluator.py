"""Deterministic margin policy evaluator using exact integer basis-point arithmetic."""

from typing import Final

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: Final[int] = 10_000

ASSET_CLASS_WEIGHT_BPS: Final[dict[AssetClass, int]] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


class MarginPolicyEvaluator:
    """Evaluates collateralized loan margin health using basis-point thresholds."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        """Initialize evaluator with maintenance and optional warning buffer in bps."""
        if maintenance_bps < 1 or maintenance_bps > BPS_DENOMINATOR:
            raise ValueError(
                f"maintenance_bps must be between 1 and {BPS_DENOMINATOR}, got {maintenance_bps}"
            )
        if warning_buffer_bps < 0 or warning_buffer_bps > BPS_DENOMINATOR:
            raise ValueError(
                f"warning_buffer_bps must be between 0 and {BPS_DENOMINATOR}, got {warning_buffer_bps}"
            )
        self._maintenance_bps: int = maintenance_bps
        self._warning_buffer_bps: int = warning_buffer_bps

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Evaluate collateral positions against loan_cents using exact integer floor division."""
        if loan_cents < 0:
            raise ValueError(f"loan_cents must be non-negative, got {loan_cents}")

        effective_collateral_cents = sum(
            (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class])
            // BPS_DENOMINATOR
            for position in positions
        )
        required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
        warn_cents = (
            loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
        ) // BPS_DENOMINATOR
        shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)

        if effective_collateral_cents < required_margin_cents:
            status = MarginStatus.LIQUIDATE
        elif effective_collateral_cents < warn_cents:
            status = MarginStatus.WARNING
        else:
            status = MarginStatus.HEALTHY

        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
