"""Exact-integer margin policy evaluation engine."""

from margin_engine.contracts import (
    BPS_DENOMINATOR,
    COLLATERAL_WEIGHT_BPS,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


def _validate_int_bounds(
    value: int,
    *,
    name: str,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Validate that value is a non-boolean int within optional inclusive bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if max_value is not None:
        if value < min_value or value > max_value:
            raise ValueError(
                f"{name} must be between {min_value} and {max_value} inclusive, got {value}"
            )
    elif value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    return value


class MarginPolicyEvaluator:
    """Evaluates collateral positions against a loan balance using basis-point policy thresholds."""

    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None:
        """Initialize evaluator with validated maintenance and warning buffer basis points."""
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
        """Evaluate collateral positions against loan_cents using exact integer arithmetic."""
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
