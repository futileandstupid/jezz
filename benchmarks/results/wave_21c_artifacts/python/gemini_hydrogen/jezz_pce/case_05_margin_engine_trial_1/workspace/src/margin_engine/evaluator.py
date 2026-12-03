"""Five-asset integer haircut and margin-status policy evaluator."""

from types import MappingProxyType
from typing import Final

import icontract
from pydantic import BaseModel

from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, jezz_callable
from margin_engine.contracts import (
    AssetClass,
    BasisPoints,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
    PositiveBasisPoints,
)

_BPS_DENOMINATOR: Final[int] = 10_000

_ASSET_HAIRCUT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType({
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
})


def _classify_margin_status(
    effective_collateral_cents: NonNegativeInt,
    required_margin_cents: NonNegativeInt,
    warning_threshold_cents: NonNegativeInt,
) -> MarginStatus:
    """Classify margin health across [0, req), [req, warn), and [warn, inf)."""
    if effective_collateral_cents < required_margin_cents:
        return MarginStatus.LIQUIDATE
    if effective_collateral_cents < warning_threshold_cents:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


class MarginPolicyEvaluator(BaseModel):
    """Deterministic integer haircut and margin-status evaluator."""

    model_config = STRICT_FROZEN_CONFIG

    maintenance_bps: PositiveBasisPoints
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
        """Evaluate collateral positions against loan margin requirements."""
        effective_collateral_cents = sum(
            (pos.market_value_cents * _ASSET_HAIRCUT_BPS[pos.asset_class]) // _BPS_DENOMINATOR
            for pos in positions
        )
        required_margin_cents = (loan_cents * self.maintenance_bps) // _BPS_DENOMINATOR
        warning_threshold_cents = (
            loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
        ) // _BPS_DENOMINATOR
        shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
        status = _classify_margin_status(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            warning_threshold_cents=warning_threshold_cents,
        )
        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
