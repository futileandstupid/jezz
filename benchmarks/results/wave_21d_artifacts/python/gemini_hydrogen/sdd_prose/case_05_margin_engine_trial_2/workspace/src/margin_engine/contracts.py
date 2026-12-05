from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

BPS_DENOMINATOR: Final[int] = 10_000


class AssetClass(StrEnum):
    """Supported collateral asset classes."""

    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    """Margin evaluation status for a lending portfolio."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


ASSET_CLASS_ADVANCE_BPS: Final[dict[AssetClass, int]] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


class CollateralPosition(BaseModel):
    """Single collateral holding valued in integer cents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    """Deterministic margin evaluation output in integer cents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
