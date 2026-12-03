"""Five-asset integer haircut and margin-status policy evaluator."""

import icontract
from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, jezz_callable
from pydantic import BaseModel

from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BPS_DENOMINATOR,
    BasisPoints,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
    PositiveBasisPoints,
)


@icontract.ensure(lambda result: result >= 0)
def _compute_effective_collateral_cents(
    positions: tuple[CollateralPosition, ...],
) -> NonNegativeInt:
    """Sum integer haircut-adjusted collateral values in cents."""
    return sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )


def _classify_margin_status(
    effective_collateral_cents: NonNegativeInt,
    required_margin_cents: NonNegativeInt,
    warning_level_cents: NonNegativeInt,
) -> MarginStatus:
    """Classify margin status across [0, req), [req, warn), and [warn, inf)."""
    if effective_collateral_cents < required_margin_cents:
        return MarginStatus.LIQUIDATE
    if effective_collateral_cents < warning_level_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Integer-exact margin policy evaluator over five collateral asset classes."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: PositiveBasisPoints
    warning_buffer_bps: BasisPoints = 0

    @icontract.require(lambda loan_cents: loan_cents >= 0)
    @icontract.ensure(
        lambda result: result.effective_collateral_cents >= 0
        and result.required_margin_cents >= 0
        and result.shortfall_cents
        == max(0, result.required_margin_cents - result.effective_collateral_cents)
    )
    @jezz_callable
    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: NonNegativeInt,
    ) -> MarginSnapshot:
        """Evaluate effective collateral, required margin, shortfall, and status."""
        effective_collateral_cents = _compute_effective_collateral_cents(positions)
        required_margin_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
        warning_level_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // BPS_DENOMINATOR
        shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
        status = _classify_margin_status(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            warning_level_cents=warning_level_cents,
        )
        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
