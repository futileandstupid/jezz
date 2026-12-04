from margin_engine.contracts import (
    ASSET_CLASS_WEIGHT_BPS,
    BPS_SCALE,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


def _validate_int_range(
    value: int,
    *,
    name: str,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Validate that value is a true int (excluding bool) within inclusive bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if value < min_value or (max_value is not None and value > max_value):
        if max_value is None:
            raise ValueError(f"{name} must be >= {min_value}, got {value}")
        raise ValueError(
            f"{name} must be between {min_value} and {max_value} inclusive, got {value}"
        )
    return value


class MarginPolicyEvaluator:
    """Evaluates portfolio collateral margin health with exact integer-cent arithmetic."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        self._maintenance_bps: int = _validate_int_range(
            maintenance_bps,
            name="maintenance_bps",
            min_value=1,
            max_value=BPS_SCALE,
        )
        self._warning_buffer_bps: int = _validate_int_range(
            warning_buffer_bps,
            name="warning_buffer_bps",
            min_value=0,
            max_value=BPS_SCALE,
        )

    @property
    def maintenance_bps(self) -> int:
        """Configured maintenance margin threshold in basis points."""
        return self._maintenance_bps

    @property
    def warning_buffer_bps(self) -> int:
        """Configured warning buffer above maintenance in basis points."""
        return self._warning_buffer_bps

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Evaluate collateral positions against loan_cents using exact integer math."""
        validated_loan_cents = _validate_int_range(
            loan_cents,
            name="loan_cents",
            min_value=0,
        )

        effective_collateral_cents = sum(
            (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class])
            // BPS_SCALE
            for position in positions
        )

        required_margin_cents = (validated_loan_cents * self._maintenance_bps) // BPS_SCALE
        warning_threshold_cents = (
            validated_loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
        ) // BPS_SCALE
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
