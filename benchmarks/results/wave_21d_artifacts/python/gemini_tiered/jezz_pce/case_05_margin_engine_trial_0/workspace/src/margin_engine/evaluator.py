"""Five-asset integer haircut and margin policy evaluator."""

from __future__ import annotations

import icontract
from pydantic import BaseModel

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, jezz_callable
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BPS_DENOMINATOR,
    BasisPoints,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
)


def _compute_effective_collateral_cents(
    positions: tuple[CollateralPosition, ...],
) -> NonNegativeInt:
    """Sum exact integer post-haircut collateral values in cents."""
    return sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )


def _classify_margin_status(
    effective_cents: NonNegativeInt,
    required_cents: NonNegativeInt,
    warning_cents: NonNegativeInt,
) -> MarginStatus:
    """Partition effective collateral into LIQUIDATE, WARNING, or HEALTHY."""
    if effective_cents < required_cents:
        return MarginStatus.LIQUIDATE
    if effective_cents < warning_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates collateral portfolios against integer maintenance and warning thresholds."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: MaintenanceBps
    warning_buffer_bps: BasisPoints = 0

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
        """Evaluate collateral positions against loan margin thresholds."""
        effective_cents = _compute_effective_collateral_cents(positions)
        required_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
        warning_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // BPS_DENOMINATOR
        shortfall_cents = max(0, required_cents - effective_cents)
        status = _classify_margin_status(effective_cents, required_cents, warning_cents)
        return MarginSnapshot(
            effective_collateral_cents=effective_cents,
            required_margin_cents=required_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
