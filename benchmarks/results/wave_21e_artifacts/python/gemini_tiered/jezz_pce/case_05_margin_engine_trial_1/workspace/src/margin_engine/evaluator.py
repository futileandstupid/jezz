"""Five-asset integer haircut and margin policy evaluator."""

import icontract
from pydantic import BaseModel

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, jezz_callable
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BASIS_POINTS_SCALE,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
    WarningBufferBps,
)


def _classify_margin_status(
    effective_collateral_cents: NonNegativeInt,
    required_margin_cents: NonNegativeInt,
    warning_threshold_cents: NonNegativeInt,
) -> MarginStatus:
    """Partition effective collateral into LIQUIDATE, WARNING, or HEALTHY."""
    if effective_collateral_cents < required_margin_cents:
        return MarginStatus.LIQUIDATE
    if effective_collateral_cents < warning_threshold_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates portfolio collateral haircuts and margin status in exact integer cents."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: MaintenanceBps
    warning_buffer_bps: WarningBufferBps = 0

    @icontract.require(lambda loan_cents: loan_cents >= 0)
    @icontract.ensure(
        lambda result: result.shortfall_cents
        == max(0, result.required_margin_cents - result.effective_collateral_cents)
    )
    @jezz_callable
    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: NonNegativeInt,
    ) -> MarginSnapshot:
        """Evaluate integer haircut collateral, required margin, shortfall, and status."""
        effective_collateral_cents = sum(
            (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class])
            // BASIS_POINTS_SCALE
            for pos in positions
        )
        required_margin_cents = (
            loan_cents * self.maintenance_bps
        ) // BASIS_POINTS_SCALE
        warning_threshold_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // BASIS_POINTS_SCALE
        shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
        status = _classify_margin_status(
            effective_collateral_cents,
            required_margin_cents,
            warning_threshold_cents,
        )
        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
