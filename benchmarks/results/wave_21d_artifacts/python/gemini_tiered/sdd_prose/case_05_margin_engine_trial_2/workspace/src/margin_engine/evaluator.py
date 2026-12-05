from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000

ASSET_CLASS_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


def _validate_strict_int(
    name: str,
    value: object,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Validate that value is a non-boolean int within the specified bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if value < min_value:
        if max_value is not None:
            raise ValueError(
                f"{name} must be between {min_value} and {max_value}, got {value}"
            )
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(
            f"{name} must be between {min_value} and {max_value}, got {value}"
        )
    return value


class MarginPolicyEvaluator:
    """Evaluates portfolio collateral against maintenance and warning margin thresholds."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        self._maintenance_bps: int = _validate_strict_int(
            "maintenance_bps",
            maintenance_bps,
            min_value=1,
            max_value=BPS_DENOMINATOR,
        )
        self._warning_buffer_bps: int = _validate_strict_int(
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
        """Evaluate effective collateral, required margin, shortfall, and margin status."""
        validated_loan_cents = _validate_strict_int(
            "loan_cents", loan_cents, min_value=0
        )

        effective_collateral_cents = 0
        for position in positions:
            weight_bps = ASSET_CLASS_BPS.get(position.asset_class)
            if weight_bps is None:
                raise ValueError(f"Unsupported asset class: {position.asset_class!r}")
            effective_collateral_cents += (
                position.market_value_cents * weight_bps
            ) // BPS_DENOMINATOR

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
