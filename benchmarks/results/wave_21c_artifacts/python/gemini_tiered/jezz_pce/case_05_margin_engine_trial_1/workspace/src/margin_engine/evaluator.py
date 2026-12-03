"""Integer haircut and margin-status policy evaluator."""

from __future__ import annotations

import icontract
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    NonNegativeInt,
    jezz_callable,
)
from pydantic import BaseModel

from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BPS_DENOMINATOR,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
    WarningBufferBps,
)


def _compute_effective_collateral(
    positions: tuple[CollateralPosition, ...],
) -> NonNegativeInt:
    return sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )


def _classify_margin_status(
    effective_cents: NonNegativeInt,
    required_cents: NonNegativeInt,
    warn_cents: NonNegativeInt,
) -> MarginStatus:
    if effective_cents < required_cents:
        return MarginStatus.LIQUIDATE
    if effective_cents < warn_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates integer collateral haircuts and margin status."""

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
        """Evaluate integer collateral haircuts and margin status for a loan."""
        effective_cents = _compute_effective_collateral(positions)
        required_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
        warn_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // BPS_DENOMINATOR
        shortfall_cents = max(0, required_cents - effective_cents)
        status = _classify_margin_status(effective_cents, required_cents, warn_cents)
        return MarginSnapshot(
            effective_collateral_cents=effective_cents,
            required_margin_cents=required_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
