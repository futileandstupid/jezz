"""Data contracts for the five-asset integer haircut and margin-status policy engine."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG, IdentifierStr, NonNegativeInt

type MaintenanceBps = Annotated[int, Field(ge=1, le=10_000)]
type WarningBufferBps = Annotated[int, Field(ge=0, le=10_000)]


class AssetClass(StrEnum):
    """Supported collateral asset classes for margin evaluation."""

    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    """Margin health classification derived from effective collateral vs. thresholds."""

    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


class CollateralPosition(BaseModel):
    """A single collateral holding valued in integer cents."""

    model_config = STRICT_FROZEN_CONFIG

    symbol: IdentifierStr
    asset_class: AssetClass
    market_value_cents: NonNegativeInt


class MarginSnapshot(BaseModel):
    """Result of evaluating collateral positions against a loan's margin policy."""

    model_config = STRICT_FROZEN_CONFIG

    effective_collateral_cents: NonNegativeInt
    required_margin_cents: NonNegativeInt
    shortfall_cents: NonNegativeInt
    status: MarginStatus
