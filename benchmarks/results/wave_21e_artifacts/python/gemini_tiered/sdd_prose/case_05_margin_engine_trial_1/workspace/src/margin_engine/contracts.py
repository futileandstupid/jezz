from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

BPS_SCALE: Final[int] = 10_000


class AssetClass(StrEnum):
    """Supported collateral asset classes."""

    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    """Margin health classification for a collateralized loan."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


ASSET_CLASS_WEIGHT_BPS: Final[Mapping[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


class CollateralPosition(BaseModel):
    """Single collateral holding valued in integer cents."""

    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    """Evaluated margin health snapshot in integer cents."""

    model_config = ConfigDict(extra="forbid")

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
