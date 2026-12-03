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
    BasisPoints,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
    PositiveBasisPoints,
)


def _classify_margin_status(
    effective_cents: NonNegativeInt,
    required_cents: NonNegativeInt,
    warn_cents: NonNegativeInt,
) -> MarginStatus:
    """Classify margin health across [0, req), [req, warn), and [warn, inf)."""
    if effective_cents < required_cents:
        return MarginStatus.LIQUIDATE
    if effective_cents < warn_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates collateral portfolios against exact integer margin thresholds."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: PositiveBasisPoints
    warning_buffer_bps: BasisPoints = 0

    @icontract.require(lambda loan_cents: loan_cents >= 0)
    @icontract.ensure(
        lambda self, positions, loan_cents, result: (
            result.required_margin_cents == (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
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
        effective_cents = sum(
            (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
            for pos in positions
        )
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
