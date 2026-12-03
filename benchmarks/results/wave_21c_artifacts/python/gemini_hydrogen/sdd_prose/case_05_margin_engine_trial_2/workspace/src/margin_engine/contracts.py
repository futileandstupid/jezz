"""Domain contracts and enumerations for the Margin Policy Engine."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    """Supported collateral asset classes."""

    CASH = "cash"            # 10_000 bps
    TREASURY = "treasury"    #  9_500 bps
    CORP_BOND = "corp_bond"  #  8_000 bps
    EQUITY = "equity"        #  7_000 bps
    CRYPTO = "crypto"        #  4_000 bps


class MarginStatus(StrEnum):
    """Margin health classification for an evaluated portfolio."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


class CollateralPosition(BaseModel):
    """Immutable collateral position valued in exact integer cents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    """Immutable margin evaluation result in exact integer cents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
