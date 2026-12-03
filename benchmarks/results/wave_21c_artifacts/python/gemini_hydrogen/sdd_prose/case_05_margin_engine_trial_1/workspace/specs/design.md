# Design Document: Margin Policy Engine (`margin_engine`)

## 1. Architecture Overview

The `margin_engine` package implements a deterministic, exact-integer collateral margin evaluation engine targeting Python 3.14 and Pydantic v2. All monetary values are represented in integer cents (`int`), and all rates and thresholds are represented in integer basis points (`bps`, where `10_000` bps = 100%). Floating-point arithmetic (`float`) is strictly prohibited across all calculations.

### Module Layout

```
src/margin_engine/
├── __init__.py          # (optional package marker if needed)
├── contracts.py         # Domain enums, Pydantic v2 data models, and advance-rate lookup table
└── evaluator.py         # MarginPolicyEvaluator class implementing policy validation and evaluation
tests/
└── test_margin_engine.py # pytest unit tests covering normal flows, boundaries, and error cases
```

### Dependency Direction

- `contracts.py` depends only on the Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `Field`).
- `evaluator.py` imports contracts and lookup tables from `margin_engine.contracts`.
- `tests/test_margin_engine.py` exercises both `margin_engine.contracts` and `margin_engine.evaluator`.

---

## 2. Module Specifications & Public API

### 2.1 `src/margin_engine/contracts.py`

Defines the domain enumerations, validated data models, and the asset-class advance rate mapping.

```python
from enum import StrEnum
from pydantic import BaseModel, Field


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
    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus


ADVANCE_RATE_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}
```

#### Design Notes (`contracts.py`)
- `AssetClass` and `MarginStatus` inherit from `enum.StrEnum` so enum members serialize cleanly to lowercase string values in Pydantic models.
- `CollateralPosition.market_value_cents` uses `Field(ge=0)` to enforce non-negative integer cent values at model instantiation time.
- `ADVANCE_RATE_BPS` is a `dict[AssetClass, int]` lookup table mapping each `AssetClass` member to its basis-point advance rate (out of `10_000`). Using a dictionary satisfies REQ-6 and avoids `if/elif` branching.

---

### 2.2 `src/margin_engine/evaluator.py`

Implements `MarginPolicyEvaluator`, responsible for validating policy parameters and evaluating collateral portfolios against a loan amount.

```python
from margin_engine.contracts import (
    ADVANCE_RATE_BPS,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000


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

--- ## 3. Algorithms & Exact Integer Arithmetic

### 3.1 Policy Initialization (`MarginPolicyEvaluator.__init__`)

1. Validate `maintenance_bps`: must satisfy `1 <= maintenance_bps <= 10_000`. If out of range, raise `ValueError` with a descriptive message.
2. Validate `warning_buffer_bps`: must satisfy `0 <= warning_buffer_bps <= 10_000`. If out of range, raise `ValueError` with a descriptive message.
3. Store `self.maintenance_bps = maintenance_bps` and `self.warning_buffer_bps = warning_buffer_bps`.

### 3.2 Margin Evaluation (`MarginPolicyEvaluator.evaluate`)

Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Loan Validation:**
   - If `loan_cents < 0`, raise `ValueError("loan_cents must be non-negative")`.

2. **Effective Collateral Calculation (REQ-8):**
   - For each position `p` in `positions`, look up `bps = ADVANCE_RATE_BPS[p.asset_class]`.
   - Compute the position's effective contribution using integer floor division:
     ```python
     (p.market_value_cents * bps) // 10_000
     ```
   - Sum across all positions:
     ```python
     effective_collateral_cents = sum(
         (p.market_value_cents * ADVANCE_RATE_BPS[p.asset_class]) // BPS_DENOMINATOR
         for p in positions
     )
     ```
   - Truncation occurs *per position* before summing, ensuring deterministic conservation of integer cents.

3. **Margin & Warning Thresholds (REQ-9):**
   - Compute `required_margin_cents` and `warning_threshold_cents` using exact integer floor division:
     ```python
     required_margin_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
     warning_threshold_cents = (
         loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
     ) // BPS_DENOMINATOR
     ```

4. **Shortfall Calculation (REQ-10):**
   ```python
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```

5. **Status Classification (REQ-11, REQ-12, REQ-13):**
   - If `effective_collateral_cents < required_margin_cents`: `status = MarginStatus.LIQUIDATE`
   - Else if `effective_collateral_cents < warning_threshold_cents`: `status = MarginStatus.WARNING`
   - Else (`effective_collateral_cents >= warning_threshold_cents`): `status = MarginStatus.HEALTHY`

   Note on boundary behavior when `warning_buffer_bps == 0`: `warning_threshold_cents == required_margin_cents`. Thus, when `effective_collateral_cents == required_margin_cents`, the first condition (`<`) is false, the second condition (`<`) is false, and the status resolves directly to `MarginStatus.HEALTHY`.

6. **Return Value:**
   - Construct and return `MarginSnapshot(effective_collateral_cents=..., required_margin_cents=..., shortfall_cents=..., status=...)`.

---

## 4. Error Handling Behavior

| Condition | Trigger | Exception Raised |
|---|---|---|
| Negative position value (`market_value_cents < 0`) | `CollateralPosition(...)` | `pydantic.ValidationError` (subclass of `ValueError`) |
| Invalid `asset_class` value | `CollateralPosition(...)` | `pydantic.ValidationError` (subclass of `ValueError`) |
| `maintenance_bps < 1` or `maintenance_bps > 10_000` | `MarginPolicyEvaluator(...)` | `ValueError` |
| `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` | `MarginPolicyEvaluator(...)` | `ValueError` |
| `loan_cents < 0` | `evaluate(positions, loan_cents)` | `ValueError` |

All exceptions are raised immediately (fail-fast) with descriptive messages; no exceptions are swallowed.

---

## 5. Verification Strategy (`tests/test_margin_engine.py`)

Unit tests authored with `pytest` will cover:
1. **Contracts & Validation:**
   - Valid `CollateralPosition` and `MarginSnapshot` construction and enum values.
   - `ValidationError` on negative `market_value_cents` and invalid `asset_class`.
   - `ADVANCE_RATE_BPS` completeness across all `AssetClass` members.
2. **Policy Configuration:**
   - Boundary valid values (`maintenance_bps` in `{1, 10_000}`, `warning_buffer_bps` in `{0, 10_000}`).
   - `ValueError` on `maintenance_bps` in `{0, -1, 10_001}` and `warning_buffer_bps` in `{-1, 10_001}`.
3. **Evaluation Scenarios & Edge Cases:**
   - Healthy diversified portfolio (`CASH` + `EQUITY`).
   - Warning state (`required_margin_cents <= effective_collateral_cents < warning_threshold_cents`) with `shortfall_cents == 0`.
   - Liquidation state (`effective_collateral_cents < required_margin_cents`) with positive `shortfall_cents`.
   - Exact boundary equality (`effective_collateral_cents == required_margin_cents` with `warning_buffer_bps=0` -> `HEALTHY`; `effective_collateral_cents == warning_threshold_cents` with `warning_buffer_bps > 0` -> `HEALTHY`; `effective_collateral_cents == required_margin_cents` with `warning_buffer_bps > 0` -> `WARNING`).
   - Per-position integer floor truncation (e.g., two `TREASURY` positions of `1` cent each yield `0` effective cents).
   - Empty positions tuple `()` and `loan_cents = 0`.
   - `ValueError` when `loan_cents < 0`.
