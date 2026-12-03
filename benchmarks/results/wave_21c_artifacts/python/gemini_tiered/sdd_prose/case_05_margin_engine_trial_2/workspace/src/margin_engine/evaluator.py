"""Margin policy evaluation using exact integer-cent arithmetic."""

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000

ASSET_CLASS_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


def _validate_int_range(
    name: str,
    value: int,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Validate that value is a non-boolean int within [min_value, max_value]."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if value < min_value or (max_value is not None and value > max_value):
        if max_value is None:
            raise ValueError(f"{name} must be >= {min_value}, got {value}")
        raise ValueError(f"{name} must be between {min_value} and {max_value}, got {value}")
    return value


class MarginPolicyEvaluator:
    """Evaluates collateral positions against a loan using basis-point thresholds."""

    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None:
        """Initialize evaluator with validated maintenance and warning buffer basis points."""
        self._maintenance_bps: int = _validate_int_range(
            "maintenance_bps",
            maintenance_bps,
            min_value=1,
            max_value=BPS_DENOMINATOR,
        )
        self._warning_buffer_bps: int = _validate_int_range(
            "warning_buffer_bps",
            warning_buffer_bps,
            min_value=0,
            max_value=BPS_DENOMINATOR,
        )

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Compute exact integer-cent margin valuation and health status."""
        validated_loan = _validate_int_range("loan_cents", loan_cents, min_value=0)

        eff = sum(
            (p.market_value_cents * ASSET_CLASS_WEIGHT_BPS[p.asset_class]) // BPS_DENOMINATOR
            for p in positions
        )
        req = (validated_loan * self._maintenance_bps) // BPS_DENOMINATOR
        warn = (
            validated_loan * (self._maintenance_bps + self._warning_buffer_bps)
        ) // BPS_DENOMINATOR
        shortfall = max(0, req - eff)

        if eff < req:
            status = MarginStatus.LIQUIDATE
        elif eff < warn:
            status = MarginStatus.WARNING
        else:
            status = MarginStatus.HEALTHY

        return MarginSnapshot(
            effective_collateral_cents=eff,
            required_margin_cents=req,
            shortfall_cents=shortfall,
            status=status,
        )
