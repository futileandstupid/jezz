"""Data contracts for the five-asset integer haircut and margin-status policy."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG, IdentifierStr, NonNegativeInt

type BasisPoints = Annotated[int, Field(ge=0, le=10_000)]
type PositiveBasisPoints = Annotated[int, Field(ge=1, le=10_000)]


class AssetClass(StrEnum):
    """Supported collateral asset classes with integer haircut schedules."""

    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    """Margin health classification for an evaluated collateral portfolio."""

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
    """Deterministic integer margin evaluation snapshot."""

    model_config = STRICT_FROZEN_CONFIG

    effective_collateral_cents: NonNegativeInt
    required_margin_cents: NonNegativeInt
    shortfall_cents: NonNegativeInt
    status: MarginStatus
