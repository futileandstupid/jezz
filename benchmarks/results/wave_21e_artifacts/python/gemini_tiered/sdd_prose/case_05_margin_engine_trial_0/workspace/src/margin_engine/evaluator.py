"""Margin policy evaluation engine using exact integer arithmetic."""

from types import MappingProxyType
from typing import Final, TypeGuard

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: Final[int] = 10_000
MIN_MAINTENANCE_BPS: Final[int] = 1
MAX_BPS: Final[int] = 10_000
MIN_WARNING_BUFFER_BPS: Final[int] = 0

ASSET_CLASS_WEIGHT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


def _is_strict_int(value: object) -> TypeGuard[int]:
    """Return True only for int instances that are not bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_int_in_range(
    value: object,
    name: str,
    min_value: int,
    max_value: int,
) -> int:
    """Validate that value is a strict integer within [min_value, max_value]."""
    if not _is_strict_int(value) or value < min_value or value > max_value:
        raise ValueError(
            f"{name} must be an integer between {min_value} and {max_value}"
        )
    return value


class MarginPolicyEvaluator:
    """Evaluates collateral positions against maintenance and warning margin policies."""

    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None:
        """Initialize evaluator with validated basis-point thresholds."""
        self._maintenance_bps: int = _validate_int_in_range(
            maintenance_bps,
            "maintenance_bps",
            MIN_MAINTENANCE_BPS,
            MAX_BPS,
        )
        self._warning_buffer_bps: int = _validate_int_in_range(
            warning_buffer_bps,
            "warning_buffer_bps",
            MIN_WARNING_BUFFER_BPS,
            MAX_BPS,
        )

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        """Compute exact integer margin valuation, shortfall, and status."""
        if not _is_strict_int(loan_cents) or loan_cents < 0:
            raise ValueError("loan_cents must be a non-negative integer")

        effective_collateral_cents = 0
        for position in positions:
            weight_bps = ASSET_CLASS_WEIGHT_BPS.get(position.asset_class)
            if weight_bps is None:
                raise ValueError(
                    f"Unsupported asset class: {position.asset_class!r}"
                )
            effective_collateral_cents += (
                position.market_value_cents * weight_bps
            ) // BPS_DENOMINATOR

        required_margin_cents = (
            loan_cents * self._maintenance_bps
        ) // BPS_DENOMINATOR
        warning_threshold_cents = (
            loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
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
