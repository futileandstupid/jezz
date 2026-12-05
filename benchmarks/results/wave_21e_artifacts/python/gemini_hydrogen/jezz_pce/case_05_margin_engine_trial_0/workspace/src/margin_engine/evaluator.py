"""Five-asset integer haircut and margin-status policy evaluator."""

from typing import Final

import icontract
from pydantic import BaseModel

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, jezz_callable
from margin_engine.contracts import (
    ASSET_COLLATERAL_BPS,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
    WarningBufferBps,
)

_BPS_DENOMINATOR: Final[int] = 10_000


def _classify_status(
    eff: NonNegativeInt,
    req: NonNegativeInt,
    warn: NonNegativeInt,
) -> MarginStatus:
    """Partition effective collateral into LIQUIDATE, WARNING, or HEALTHY."""
    if eff < req:
        return MarginStatus.LIQUIDATE
    if eff < warn:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates collateral positions against integer basis-point margin thresholds."""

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
        """Compute exact integer effective collateral, required margin, shortfall, and status."""
        eff = sum(
            (pos.market_value_cents * ASSET_COLLATERAL_BPS[pos.asset_class])
            // _BPS_DENOMINATOR
            for pos in positions
        )
        req = (loan_cents * self.maintenance_bps) // _BPS_DENOMINATOR
        warn = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // _BPS_DENOMINATOR
        shortfall = max(0, req - eff)
        status = _classify_status(eff, req, warn)
        return MarginSnapshot(
            effective_collateral_cents=eff,
            required_margin_cents=req,
            shortfall_cents=shortfall,
            status=status,
        )
