"""Five-asset integer haircut and margin-status policy evaluator."""

from typing import Final

import icontract
from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt, jezz_callable
from pydantic import BaseModel

from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    Bps,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
    PositiveBps,
)

_BPS_DENOMINATOR: Final[PositiveInt] = 10_000


@icontract.require(lambda effective_cents: effective_cents >= 0)
@icontract.require(lambda required_cents: required_cents >= 0)
@icontract.require(lambda warning_cents: warning_cents >= 0)
@icontract.ensure(lambda result: result in MarginStatus)
def _classify_status(
    effective_cents: NonNegativeInt,
    required_cents: NonNegativeInt,
    warning_cents: NonNegativeInt,
) -> MarginStatus:
    if effective_cents < required_cents:
        return MarginStatus.LIQUIDATE
    if effective_cents < warning_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates collateral positions against maintenance and warning margin thresholds."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: PositiveBps
    warning_buffer_bps: Bps = 0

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
        """Evaluate collateral positions against a loan balance."""
        effective_cents = sum(
            (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // _BPS_DENOMINATOR
            for pos in positions
        )
        required_cents = (loan_cents * self.maintenance_bps) // _BPS_DENOMINATOR
        warning_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // _BPS_DENOMINATOR
        shortfall_cents = max(0, required_cents - effective_cents)
        status = _classify_status(effective_cents, required_cents, warning_cents)
        return MarginSnapshot(
            effective_collateral_cents=effective_cents,
            required_margin_cents=required_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
