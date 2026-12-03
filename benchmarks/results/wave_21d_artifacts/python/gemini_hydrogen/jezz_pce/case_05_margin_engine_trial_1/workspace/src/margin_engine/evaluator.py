"""Five-asset integer haircut and margin-status policy evaluator."""

from types import MappingProxyType
from typing import Final

import icontract
from pydantic import BaseModel

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, jezz_callable
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
    WarningBufferBps,
)

_BPS_DENOMINATOR: Final[int] = 10_000
_HAIRCUT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType({
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
})


def _compute_effective_collateral(positions: tuple[CollateralPosition, ...]) -> NonNegativeInt:
    return sum(
        (pos.market_value_cents * _HAIRCUT_BPS[pos.asset_class]) // _BPS_DENOMINATOR
        for pos in positions
    )


def _classify_status(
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
    """Evaluator for five-asset integer haircut and margin-status policy."""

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
        """Compute exact integer margin snapshot for collateral positions and loan."""
        effective_cents = _compute_effective_collateral(positions)
        required_cents = (loan_cents * self.maintenance_bps) // _BPS_DENOMINATOR
        warn_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // _BPS_DENOMINATOR
        shortfall_cents = max(0, required_cents - effective_cents)
        status = _classify_status(effective_cents, required_cents, warn_cents)
        return MarginSnapshot(
            effective_collateral_cents=effective_cents,
            required_margin_cents=required_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
