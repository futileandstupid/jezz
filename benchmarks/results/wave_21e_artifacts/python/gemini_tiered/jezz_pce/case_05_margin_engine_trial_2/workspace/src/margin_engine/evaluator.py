"""Margin policy evaluator using exact integer basis-point arithmetic."""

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


@icontract.require(lambda positions: all(p.market_value_cents >= 0 for p in positions))
@icontract.ensure(lambda result: result >= 0)
def _compute_effective_collateral(positions: tuple[CollateralPosition, ...]) -> NonNegativeInt:
    """Sum exact integer haircut-adjusted collateral values across positions."""
    return sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )


@icontract.require(
    lambda effective_cents, required_cents, warn_cents: (
        effective_cents >= 0 and required_cents >= 0 and warn_cents >= required_cents
    )
)
def _classify_status(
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
    """Exact integer margin policy evaluator."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: MaintenanceBps
    warning_buffer_bps: WarningBufferBps = 0

    @icontract.require(lambda loan_cents: loan_cents >= 0)
    @icontract.ensure(
        lambda result: (
            result.effective_collateral_cents >= 0
            and result.required_margin_cents >= 0
            and result.shortfall_cents
            == max(0, result.required_margin_cents - result.effective_collateral_cents)
        )
    )
    @jezz_callable
    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: NonNegativeInt,
    ) -> MarginSnapshot:
        """Evaluate collateral positions against loan margin requirements."""
        eff = _compute_effective_collateral(positions)
        req = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
        warn = (loan_cents * (self.maintenance_bps + self.warning_buffer_bps)) // BPS_DENOMINATOR
        shortfall = max(0, req - eff)
        status = _classify_status(eff, req, warn)
        return MarginSnapshot(
            effective_collateral_cents=eff,
            required_margin_cents=req,
            shortfall_cents=shortfall,
            status=status,
        )


__all__ = ["MarginPolicyEvaluator"]
