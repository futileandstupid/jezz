"""Integer-exact margin policy evaluation logic."""

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

ASSET_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


class MarginPolicyEvaluator:
    """Evaluates collateralized loan portfolios using exact integer cent arithmetic."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        if not (1 <= maintenance_bps <= 10_000):
            raise ValueError(
                f"maintenance_bps must be between 1 and 10_000 inclusive, got {maintenance_bps}"
            )
        if not (0 <= warning_buffer_bps <= 10_000):
            raise ValueError(
                f"warning_buffer_bps must be between 0 and 10_000 inclusive, got {warning_buffer_bps}"
            )
        self.maintenance_bps: int = maintenance_bps
        self.warning_buffer_bps: int = warning_buffer_bps

    def evaluate(
        self, positions: tuple[CollateralPosition, ...], loan_cents: int
    ) -> MarginSnapshot:
        """Evaluate portfolio collateral against loan_cents and return a MarginSnapshot."""
        if loan_cents < 0:
            raise ValueError(f"loan_cents must be non-negative, got {loan_cents}")

        effective_collateral_cents = sum(
            (p.market_value_cents * ASSET_WEIGHT_BPS[p.asset_class]) // 10_000
            for p in positions
        )
        required_margin_cents = (loan_cents * self.maintenance_bps) // 10_000
        warn = (loan_cents * (self.maintenance_bps + self.warning_buffer_bps)) // 10_000
        shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)

        if effective_collateral_cents < required_margin_cents:
            status = MarginStatus.LIQUIDATE
        elif effective_collateral_cents < warn:
            status = MarginStatus.WARNING
        else:
            status = MarginStatus.HEALTHY

        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
