"""Five-asset integer haircut and margin-status policy evaluator."""

from types import MappingProxyType
from typing import Final

import icontract
from pydantic import BaseModel

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
)
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MaintenanceBps,
    MarginSnapshot,
    MarginStatus,
    WarningBufferBps,
)

_BPS_DENOMINATOR: Final[PositiveInt] = 10_000
_HAIRCUT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


def _classify_status(
    eff_cents: NonNegativeInt,
    req_cents: NonNegativeInt,
    warn_cents: NonNegativeInt,
) -> MarginStatus:
    """Classify margin health across [0, req), [req, warn), and [warn, inf)."""
    if eff_cents < req_cents:
        return MarginStatus.LIQUIDATE
    if eff_cents < warn_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Evaluates collateral positions against integer basis-point margin thresholds."""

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
        """Compute exact integer haircutted collateral, margin requirements, and status."""
        eff_cents = sum(
            (pos.market_value_cents * _HAIRCUT_BPS[pos.asset_class]) // _BPS_DENOMINATOR
            for pos in positions
        )
        req_cents = (loan_cents * self.maintenance_bps) // _BPS_DENOMINATOR
        warn_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // _BPS_DENOMINATOR
        shortfall_cents = max(0, req_cents - eff_cents)
        status = _classify_status(eff_cents, req_cents, warn_cents)
        return MarginSnapshot(
            effective_collateral_cents=eff_cents,
            required_margin_cents=req_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
