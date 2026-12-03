from margin_engine.contracts import (
    ASSET_CLASS_ADVANCE_BPS,
    BPS_DENOMINATOR,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


def _validate_int(
    value: object,
    name: str,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Validate that value is a non-bool int within [min_value, max_value]."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int, got {type(value).__name__}")
    if value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {value}")
    return value


class MarginPolicyEvaluator:
    """Evaluates collateral portfolios against exact-integer margin policy thresholds."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        self._maintenance_bps: int = _validate_int(
            maintenance_bps,
            "maintenance_bps",
            min_value=1,
            max_value=BPS_DENOMINATOR,
        )
        self._warning_buffer_bps: int = _validate_int(
            warning_buffer_bps,
            "warning_buffer_bps",
            min_value=0,
            max_value=BPS_DENOMINATOR,
        )

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Compute exact effective collateral, required margin, shortfall, and status."""
        validated_loan = _validate_int(loan_cents, "loan_cents", min_value=0)

        effective_collateral_cents = sum(
            (position.market_value_cents * ASSET_CLASS_ADVANCE_BPS[position.asset_class])
            // BPS_DENOMINATOR
            for position in positions
        )
        required_margin_cents = (validated_loan * self._maintenance_bps) // BPS_DENOMINATOR
        warning_threshold_cents = (
            validated_loan * (self._maintenance_bps + self._warning_buffer_bps)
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
