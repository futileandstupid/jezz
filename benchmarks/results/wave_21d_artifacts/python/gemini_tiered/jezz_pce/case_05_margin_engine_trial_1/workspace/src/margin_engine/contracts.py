"""Data contracts for the five-asset integer haircut and margin policy engine."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
)

type BasisPoints = Annotated[int, Field(ge=0, le=10_000)]
type MaintenanceBps = Annotated[int, Field(ge=1, le=10_000)]
type WarningBufferBps = Annotated[int, Field(ge=0, le=10_000)]


class AssetClass(StrEnum):
    """Supported collateral asset classes with distinct haircut tiers."""

    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    """Margin account health state derived from collateral vs. thresholds."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


BPS_DENOMINATOR: Final[int] = 10_000

ASSET_HAIRCUT_BPS: Final[MappingProxyType[AssetClass, BasisPoints]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


class CollateralPosition(BaseModel):
    """Immutable collateral holding valued in exact integer cents."""

    model_config = STRICT_FROZEN_CONFIG

    symbol: IdentifierStr
    asset_class: AssetClass
    market_value_cents: NonNegativeInt


class MarginSnapshot(BaseModel):
    """Immutable evaluation snapshot of collateral, margin requirements, and status."""

    model_config = STRICT_FROZEN_CONFIG

    effective_collateral_cents: NonNegativeInt
    required_margin_cents: NonNegativeInt
    shortfall_cents: NonNegativeInt
    status: MarginStatus
