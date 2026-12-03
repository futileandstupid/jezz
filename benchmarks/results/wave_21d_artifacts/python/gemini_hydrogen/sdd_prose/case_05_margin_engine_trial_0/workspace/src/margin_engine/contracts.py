"""Domain enums and strict Pydantic data contracts for the margin engine."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    """Supported collateral asset classes with basis-point haircuts."""

    CASH = "cash"            # 10_000 bps
    TREASURY = "treasury"    # 9_500 bps
    CORP_BOND = "corp_bond"  # 8_000 bps
    EQUITY = "equity"        # 7_000 bps
    CRYPTO = "crypto"        # 4_000 bps


class MarginStatus(StrEnum):
    """Portfolio margin health classification."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


class CollateralPosition(BaseModel):
    """Single collateral holding valued in non-negative integer cents."""

    model_config = ConfigDict(extra="forbid")
    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    """Deterministic margin evaluation result in exact integer cents."""

    model_config = ConfigDict(extra="forbid")
    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
