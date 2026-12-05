# design.md
# Margin Engine Design

## 1. Architecture Overview

The `margin_engine` package provides deterministic collateralized loan margin evaluation using exact integer basis-point arithmetic (`10_000` bps = 100%). The design separates immutable/validated data contracts from policy evaluation logic:

- `src/margin_engine/__init__.py`: Package initialization.
- `src/margin_engine/contracts.py`: `StrEnum` definitions (`AssetClass`, `MarginStatus`) and Pydantic v2 `BaseModel` schemas (`CollateralPosition`, `MarginSnapshot`) with strict extra-field rejection.
- `src/margin_engine/evaluator.py`: `ASSET_CLASS_WEIGHT_BPS` lookup table and `MarginPolicyEvaluator` implementing exact integer floor-division margin calculations.
- `tests/test_margin_engine.py`: `pytest` unit tests covering all acceptance scenarios, boundary conditions, integer truncation, and validation errors.

Target runtime is Python 3.14.

## 2. Module & Public Interface Definitions

### 2.1 `src/margin_engine/contracts.py`

```python
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


class CollateralPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

**Design Notes:**
- `ConfigDict(extra="forbid")` is applied to both `CollateralPosition` and `MarginSnapshot` so any unexpected JSON/keyword fields raise `pydantic.ValidationError` (Article IV, Requirement 5).
- `market_value_cents: int = Field(ge=0)` enforces non-negative integer cents at schema construction time.

### 2.2 `src/margin_engine/evaluator.py`

```python
from typing import Final

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: Final[int] = 10_000

ASSET_CLASS_WEIGHT_BPS: Final[dict[AssetClass, int]] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        ...
```

**Design Notes:**
- `ASSET_CLASS_WEIGHT_BPS` uses a dictionary lookup table indexed by `AssetClass` rather than `if/elif` branching (Article VI, Requirement 1).
- `MarginPolicyEvaluator` encapsulates only policy configuration (`maintenance_bps`, `warning_buffer_bps`) and margin evaluation (Article VI).

## 3. Algorithms & Arithmetic Specification

All calculations use exact Python integer arithmetic (`*` and `//` with `BPS_DENOMINATOR = 10_000`). Floating-point types (`float`) and division (`/`) are strictly prohibited (Article III, Requirement 2).

Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int` (`loan_cents >= 0`):

1. **Effective Collateral (cents):**
   Each position's haircut-adjusted value is truncated individually before summation:
   ```python
   effective_collateral_cents = sum(
       (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class])
       // BPS_DENOMINATOR
       for position in positions
   )
   ```
   An empty `positions` tuple `()` yields `0`.

2. **Required Margin & Warning Threshold (cents):**
   ```python
   required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
   warn_cents = (
       loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
   ) // BPS_DENOMINATOR
   ```

3. **Shortfall (cents):**
   ```python
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```

4. **Status Classification:**
   ```python
   if effective_collateral_cents < required_margin_cents:
       status = MarginStatus.LIQUIDATE
   elif effective_collateral_cents < warn_cents:
       status = MarginStatus.WARNING
   else:
       status = MarginStatus.HEALTHY
   ```
   - When `warning_buffer_bps == 0`, `warn_cents == required_margin_cents`, so `WARNING` is unreachable and `effective_collateral_cents == required_margin_cents` resolves to `MarginStatus.HEALTHY`.
   - When `loan_cents == 0` and `positions == ()`, `effective_collateral_cents == 0`, `required_margin_cents == 0`, `warn_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

## 4. Input Validation & Error Handling

| Component | Invalid Condition | Exception Raised |
|---|---|---|
| `CollateralPosition` | `market_value_cents < 0` | `pydantic.ValidationError` |
| `CollateralPosition` | Unexpected extra field | `pydantic.ValidationError` |
| `CollateralPosition` | Unknown `asset_class` | `pydantic.ValidationError` |
| `MarginSnapshot` | Unexpected extra field | `pydantic.ValidationError` |
| `MarginPolicyEvaluator.__init__` | `maintenance_bps < 1` or `maintenance_bps > 10_000` | `ValueError` with descriptive message |
| `MarginPolicyEvaluator.__init__` | `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` | `ValueError` with descriptive message |
| `MarginPolicyEvaluator.evaluate` | `loan_cents < 0` | `ValueError` with descriptive message |

All validation failures fail fast with descriptive error messages and no silent exception swallowing (Article V).

## 5. Verification Plan (`tests/test_margin_engine.py`)

The `pytest` suite will verify:
1. **Acceptance Scenarios:**
   - Mixed collateral healthy portfolio (`CASH` + `EQUITY`, `status == HEALTHY`, `shortfall_cents == 0`).
   - Warning zone (`CRYPTO`, `required_margin_cents <= effective_collateral_cents < warn_cents`, `status == WARNING`).
   - Liquidation trigger (`CORP_BOND`, `effective_collateral_cents < required_margin_cents`, `status == LIQUIDATE`, positive `shortfall_cents`).
   - Zero boundary (`positions=()`, `loan_cents=0`, `warning_buffer_bps=0`, `status == HEALTHY`).
2. **Asset Class Haircut Weights & Integer Floor Division:**
   - Individual weights for all 5 `AssetClass` members (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`).
   - Odd cent values demonstrating exact integer floor truncation per position rather than floating-point rounding.
3. **Boundary Equality:**
   - `effective_collateral_cents == required_margin_cents` with `warning_buffer_bps > 0` -> `WARNING`.
   - `effective_collateral_cents == warn_cents` -> `HEALTHY`.
4. **Validation & Error Cases:**
   - `CollateralPosition` rejecting `market_value_cents = -1` and unexpected extra fields (`ValidationError`).
   - `MarginPolicyEvaluator` rejecting `maintenance_bps` in `{0, -1, 10_001}` and `warning_buffer_bps` in `{-1, 10_001}` (`ValueError`).
   - `evaluate` rejecting `loan_cents = -1` (`ValueError`).
