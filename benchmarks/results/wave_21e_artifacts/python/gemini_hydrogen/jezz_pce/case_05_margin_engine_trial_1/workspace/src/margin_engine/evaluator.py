"""Five-asset integer haircut and margin-status policy evaluator."""

from typing import Final

import icontract
from pydantic import BaseModel

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt, jezz_callable
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    Bps,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
)

_BPS_DENOMINATOR: Final[PositiveInt] = 10_000


def _classify_margin_status(
    effective_cents: NonNegativeInt,
    required_cents: NonNegativeInt,
    warn_cents: NonNegativeInt,
) -> MarginStatus:
    """Partition collateral level into LIQUIDATE, WARNING, or HEALTHY."""
    if effective_cents < required_cents:
        return MarginStatus.LIQUIDATE
    if effective_cents < warn_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Integer basis-point collateral haircut and margin-status evaluator."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: MaintenanceBps
    warning_buffer_bps: Bps = 0

    @icontract.require(lambda loan_cents: loan_cents >= 0)
    @icontract.ensure(
        lambda result: (
            result.shortfall_cents
            == max(0, result.required_margin_cents - result.effective_collateral_cents)
        )
    )
    @jezz_callable
    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: NonNegativeInt,
    ) -> MarginSnapshot:
        """Evaluate effective collateral, required margin, shortfall, and status."""
        effective_cents = sum(
            (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // _BPS_DENOMINATOR
            for pos in positions
        )
        required_cents = (loan_cents * self.maintenance_bps) // _BPS_DENOMINATOR
        warn_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // _BPS_DENOMINATOR
        shortfall_cents = max(0, required_cents - effective_cents)
        status = _classify_margin_status(effective_cents, required_cents, warn_cents)
        return MarginSnapshot(
            effective_collateral_cents=effective_cents,
            required_margin_cents=required_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
