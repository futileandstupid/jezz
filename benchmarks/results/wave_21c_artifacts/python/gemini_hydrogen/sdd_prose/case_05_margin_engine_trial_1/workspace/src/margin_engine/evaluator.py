from margin_engine.contracts import (
    ADVANCE_RATE_BPS,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000


class MarginPolicyEvaluator:
    """Evaluates collateral portfolios using exact integer basis-point arithmetic."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        if not 1 <= maintenance_bps <= BPS_DENOMINATOR:
            raise ValueError(
                f"maintenance_bps must be between 1 and {BPS_DENOMINATOR}, got {maintenance_bps}"
            )
        if not 0 <= warning_buffer_bps <= BPS_DENOMINATOR:
            raise ValueError(
                f"warning_buffer_bps must be between 0 and {BPS_DENOMINATOR}, got {warning_buffer_bps}"
            )
        self.maintenance_bps: int = maintenance_bps
        self.warning_buffer_bps: int = warning_buffer_bps

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Compute effective collateral, margin requirements, shortfall, and status."""
        if loan_cents < 0:
            raise ValueError(f"loan_cents must be non-negative, got {loan_cents}")

        effective_collateral_cents = sum(
            (p.market_value_cents * ADVANCE_RATE_BPS[p.asset_class]) // BPS_DENOMINATOR
            for p in positions
        )
        required_margin_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
        warning_threshold_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // BPS_DENOMINATOR
        shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)

        if effective_collateral_cents < required_margin_cents:
            status = MarginStatus.LIQUIDATE
        elif effective_collateral_cents < warning_threshold_cents:
            status = MarginStatus.WARNING
        else:
            status = MarginStatus.HEALTHY

        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
