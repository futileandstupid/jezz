"""Integer haircut and margin-status policy evaluator."""

import icontract
from pydantic import BaseModel

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    NonNegativeInt,
    jezz_callable,
)
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BPS_DENOMINATOR,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
    WarningBufferBps,
)


def _compute_effective_collateral(positions: tuple[CollateralPosition, ...]) -> NonNegativeInt:
    """Sum integer basis-point haircutted values across all collateral positions."""
    total_cents = 0
    for position in positions:
        haircut_bps = ASSET_HAIRCUT_BPS[position.asset_class]
        total_cents += (position.market_value_cents * haircut_bps) // BPS_DENOMINATOR
    return total_cents


def _classify_margin_status(
    effective_cents: NonNegativeInt,
    required_cents: NonNegativeInt,
    warn_cents: NonNegativeInt,
) -> MarginStatus:
    """Partition effective collateral into LIQUIDATE, WARNING, or HEALTHY."""
    if effective_cents < required_cents:
        return MarginStatus.LIQUIDATE
    if effective_cents < warn_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates integer collateral haircuts and margin health status."""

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
        """Compute exact integer margin metrics and status for a collateral portfolio."""
        effective_cents = _compute_effective_collateral(positions)
        required_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
        warn_bps = self.maintenance_bps + self.warning_buffer_bps
        warn_cents = (loan_cents * warn_bps) // BPS_DENOMINATOR
        shortfall_cents = max(0, required_cents - effective_cents)
        status = _classify_margin_status(effective_cents, required_cents, warn_cents)
        return MarginSnapshot(
            effective_collateral_cents=effective_cents,
            required_margin_cents=required_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
