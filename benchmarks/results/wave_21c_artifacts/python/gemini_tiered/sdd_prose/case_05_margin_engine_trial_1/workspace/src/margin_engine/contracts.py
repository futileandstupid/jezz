"""Data contracts for collateral positions and margin evaluation snapshots."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    """Supported collateral asset classes."""

    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    """Account margin health classification."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


class CollateralPosition(BaseModel):
    """Validated collateral holding valued in integer cents."""

    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    """Result of evaluating collateral positions against a loan balance."""

    model_config = ConfigDict(extra="forbid")

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
