from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: Final[int] = 10_000
MIN_MAINTENANCE_BPS: Final[int] = 1
MIN_WARNING_BUFFER_BPS: Final[int] = 0
MAX_BPS: Final[int] = 10_000

ASSET_CLASS_ADVANCE_RATES_BPS: Final[Mapping[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


def _validate_int_in_range(
    value: int,
    *,
    name: str,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Validate that value is a non-boolean int within [min_value, max_value]."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int, got {type(value).__name__}")
    if value < min_value or (max_value is not None and value > max_value):
        bound = (
            f"[{min_value}, {max_value}]"
            if max_value is not None
            else f">= {min_value}"
        )
        raise ValueError(f"{name} must be in {bound}, got {value}")
    return value


class MarginPolicyEvaluator:
    """Evaluates collateralized loan margin health using exact integer basis-point arithmetic."""

    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        self._maintenance_bps: int = _validate_int_in_range(
            maintenance_bps,
            name="maintenance_bps",
            min_value=MIN_MAINTENANCE_BPS,
            max_value=MAX_BPS,
        )
        self._warning_buffer_bps: int = _validate_int_in_range(
            warning_buffer_bps,
            name="warning_buffer_bps",
            min_value=MIN_WARNING_BUFFER_BPS,
            max_value=MAX_BPS,
        )

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Compute effective collateral, margin requirements, shortfall, and margin status."""
        validated_loan_cents = _validate_int_in_range(
            loan_cents,
            name="loan_cents",
            min_value=0,
        )

        effective_collateral_cents = 0
        for position in positions:
            advance_bps = ASSET_CLASS_ADVANCE_RATES_BPS.get(position.asset_class)
            if advance_bps is None:
                raise ValueError(f"Unsupported asset_class: {position.asset_class!r}")
            effective_collateral_cents += (
                position.market_value_cents * advance_bps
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
