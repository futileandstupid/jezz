"""Data contracts for the five-asset integer haircut and margin-status evaluator."""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

from jezz.guards import STRICT_FROZEN_CONFIG, IdentifierStr, NonNegativeInt
from pydantic import BaseModel, Field

BPS_DENOMINATOR: Final[int] = 10_000

type BasisPoints = Annotated[int, Field(ge=0, le=BPS_DENOMINATOR)]
type PositiveBasisPoints = Annotated[int, Field(ge=1, le=BPS_DENOMINATOR)]


class AssetClass(StrEnum):
    """Supported collateral asset classes with fixed integer haircut schedules."""

    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


ASSET_HAIRCUT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


class MarginStatus(StrEnum):
    """Margin health classification derived from effective collateral vs. thresholds."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


class CollateralPosition(BaseModel):
    """Single collateral holding valued in integer cents."""

    model_config = STRICT_FROZEN_CONFIG

    symbol: IdentifierStr
    asset_class: AssetClass
    market_value_cents: NonNegativeInt


class MarginSnapshot(BaseModel):
    """Point-in-time integer margin evaluation outcome."""

    model_config = STRICT_FROZEN_CONFIG

    effective_collateral_cents: NonNegativeInt
    required_margin_cents: NonNegativeInt
    shortfall_cents: NonNegativeInt
    status: MarginStatus
