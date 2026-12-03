"""Exact-integer margin policy evaluation service."""

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000

COLLATERAL_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


def _validate_int_bounds(
    value: int,
    *,
    name: str,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Ensure value is an integer (excluding bool) within the given closed bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if value < min_value or (max_value is not None and value > max_value):
        upper = f"..{max_value}" if max_value is not None else " or greater"
        raise ValueError(f"{name} must be in {min_value}{upper}, got {value}")
    return value


class MarginPolicyEvaluator:
    """Evaluates collateral portfolios against maintenance and warning margin thresholds."""

    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None:
        self._maintenance_bps: int = _validate_int_bounds(
            maintenance_bps,
            name="maintenance_bps",
            min_value=1,
            max_value=BPS_DENOMINATOR,
        )
        self._warning_buffer_bps: int = _validate_int_bounds(
            warning_buffer_bps,
            name="warning_buffer_bps",
            min_value=0,
            max_value=BPS_DENOMINATOR,
        )

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Compute exact effective collateral, required margin, shortfall, and status."""
        validated_loan_cents = _validate_int_bounds(
            loan_cents,
            name="loan_cents",
            min_value=0,
        )

        effective_collateral_cents = sum(
            (position.market_value_cents * COLLATERAL_WEIGHT_BPS[position.asset_class])
            // BPS_DENOMINATOR
            for position in positions
        )

        required_margin_cents = (
            validated_loan_cents * self._maintenance_bps
        ) // BPS_DENOMINATOR
        warning_threshold_cents = (
            validated_loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
        ) // BPS_DENOMINATOR

        shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)

        if effective_collateral_cents < required_margin_cents:
            status = MarginStatus.LIQUIDATE
        elif effective_collateral_cents < warning_threshold_cents:
            status = MarginStatus.WARNING
        else:
            status = MarginStatus.HEALTHY

        return MarginSnapshot(
            effective_collateral_cents=effective_collateral_cents,
            required_margin_cents=required_margin_cents,
            shortfall_cents=shortfall_cents,
            status=status,
        )
