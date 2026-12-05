# Margin Engine Design (`design.md`)

## 1. Overview & Architectural Principles

This document defines the technical architecture, public interfaces, integer-exact algorithms, and error-handling behavior for the `margin_engine` package, derived from `spec.md` and governed by the Project Engineering Constitution.

### Design Invariants
- **Specification Primacy (Article I):** All module paths, class/enum names, field names, and method signatures match `spec.md` verbatim.
- **Type Safety & Data Modeling (Article II):** Targets Python 3.14 with full type annotations, `enum.StrEnum` for closed categorical domains, and `pydantic.BaseModel` with `ConfigDict(extra="forbid")` for structured records.
- **Exact Integer Arithmetic (Article III):** All monetary amounts are represented in integer cents (`int`) and all ratios in integer basis points (`bps`, `10_000 bps == 100%`). No `float` values or floating-point operations are permitted anywhere in valuation or margin calculations.
- **Fault Handling (Article V):** Invalid policy parameters, negative loans, and malformed models fail fast with descriptive `ValueError` or Pydantic `ValidationError` exceptions.
- **Cohesion & Lookup Tables (Article VI):** `contracts.py` owns domain types and the asset-weight lookup table; `evaluator.py` owns policy validation and margin evaluation.

---

## 2. Module Architecture

```text
src/margin_engine/
├── __init__.py       # Package marker / optional public exports
├── contracts.py      # Domain enums, asset weight lookup table, Pydantic models
└── evaluator.py      # MarginPolicyEvaluator class & exact integer evaluation
tests/
└── test_margin_engine.py  # Pytest suite covering scenarios, boundaries, and errors
```

### Dependency Direction
- `contracts.py` depends only on the Python standard library (`enum`, `types`, `typing`) and `pydantic`.
- `evaluator.py` depends on `margin_engine.contracts`.
- `tests/test_margin_engine.py` exercises both modules via `pytest`.

---

## 3. Public Interfaces & Module Specifications

### 3.1 `src/margin_engine/contracts.py`

#### Constants & Lookup Table
```python
from enum import StrEnum
from types import MappingProxyType
from pydantic import BaseModel, ConfigDict, Field

BPS_DENOMINATOR: int = 10_000
```

#### `AssetClass(StrEnum)`
Defines supported collateral asset classes:
```python
class AssetClass(StrEnum):
    CASH = "cash"          # 10_000 bps
    TREASURY = "treasury"  # 9_500 bps
    CORP_BOND = "corp_bond"# 8_000 bps
    EQUITY = "equity"      # 7_000 bps
    CRYPTO = "crypto"      # 4_000 bps
```

#### `ASSET_WEIGHT_BPS`
Immutable lookup table mapping each `AssetClass` to its exact collateralization weight in basis points (Article VI):
```python
ASSET_WEIGHT_BPS: MappingProxyType[AssetClass, int] = MappingProxyType({
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
})
```

#### `MarginStatus(StrEnum)`
Defines account margin health states:
```python
class MarginStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"
```

#### `CollateralPosition(BaseModel)`
Represents a single collateral holding:
```python
class CollateralPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)
```

#### `MarginSnapshot(BaseModel)`
Represents the deterministic output of a margin evaluation:
```python
class MarginSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

---

### 3.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    ASSET_WEIGHT_BPS,
    BPS_DENOMINATOR,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...
    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

#### Constructor Behavior (`__init__`)
- Validates `maintenance_bps`: must be an `int` (not `bool`) in `[1, 10_000]`.
- Validates `warning_buffer_bps`: must be an `int` (not `bool`) in `[0, 10_000]`.
- Stores `_maintenance_bps: int` and `_warning_buffer_bps: int`.

#### Evaluation Method (`evaluate`)
- Accepts `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`.
- Validates `loan_cents`: must be an `int` (not `bool`) and `>= 0`.
- Computes effective collateral, required margin, warning threshold, shortfall, and status using exact integer floor division.
- Returns a `MarginSnapshot` instance.

---

## 4. Algorithms & Invariants

### 4.1 Exact Integer Collateral & Margin Calculation
All calculations use Python arbitrary-precision integers with floor division (`// 10_000`):

1. **Effective Collateral:**
   ```python
   effective_collateral_cents = sum(
       (position.market_value_cents * ASSET_WEIGHT_BPS[position.asset_class]) // BPS_DENOMINATOR
       for position in positions
   )
   ```
   - Per-position floor division ensures each position's haircut truncates deterministically toward zero (since `market_value_cents >= 0` and weight `> 0`) before summing.
   - Empty `positions = ()` yields `0`.

2. **Required Margin & Warning Threshold:**
   ```python
   required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
   warning_threshold_cents = (
       loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
   ) // BPS_DENOMINATOR
   ```
   - Note: `warning_threshold_cents >= required_margin_cents` always holds because `loan_cents >= 0` and `warning_buffer_bps >= 0`.

3. **Shortfall:**
   ```python
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```
   - Strictly non-negative (`>= 0`).
   - Equals `0` whenever `status` is `WARNING` or `HEALTHY`.

### 4.2 Status Classification
Evaluated via ordered threshold comparison:

| Condition | `status` | `shortfall_cents` |
| --- | --- | --- |
| `effective_collateral_cents < required_margin_cents` | `MarginStatus.LIQUIDATE` | `required_margin_cents - effective_collateral_cents` |
| `required_margin_cents <= effective_collateral_cents < warning_threshold_cents` | `MarginStatus.WARNING` | `0` |
| `effective_collateral_cents >= warning_threshold_cents` | `MarginStatus.HEALTHY` | `0` |

- When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, so the `WARNING` band is empty and `effective_collateral_cents == required_margin_cents` resolves to `MarginStatus.HEALTHY`.

---

## 5. Error-Handling & Input Validation

| Input / Condition | Layer | Exception | Message / Behavior |
| --- | --- | --- | --- |
| `market_value_cents < 0` | `CollateralPosition` | `pydantic.ValidationError` | Enforced by `Field(ge=0)` |
| Extra/unexpected fields on `CollateralPosition` or `MarginSnapshot` | Pydantic models | `pydantic.ValidationError` | Enforced by `ConfigDict(extra="forbid")` |
| Invalid `asset_class` or `status` value or wrong field types | Pydantic models | `pydantic.ValidationError` | Enforced by Pydantic type/enum validation |
| `maintenance_bps` not `int` (or `bool`) or outside `1..10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid range `1..10_000` |
| `warning_buffer_bps` not `int` (or `bool`) or outside `0..10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid range `0..10_000` |
| `loan_cents` not `int` (or `bool`) or `< 0` | `MarginPolicyEvaluator.evaluate` | `ValueError` | Descriptive message stating `loan_cents` must be a non-negative integer |

Note on `bool` in Python: Because `bool` is a subclass of `int`, explicit `isinstance(x, bool)` guards prevent `True`/`False` from being silently accepted as `1`/`0` in `MarginPolicyEvaluator`.

---

## 6. Verification & Testing Plan (`tests/test_margin_engine.py`)

Unit tests will verify:
1. **Asset Class Weights & Enums:** All 5 `AssetClass` members and 3 `MarginStatus` members match `spec.md` string values and basis-point weights.
2. **Model Validation:**
   - Negative `market_value_cents` raises `ValidationError`.
   - Extra fields on `CollateralPosition` and `MarginSnapshot` raise `ValidationError` (`extra="forbid"`).
   - Malformed types raise `ValidationError`.
3. **Policy Construction Validation:**
   - `maintenance_bps` at `0`, `10_001`, `-5`, or `bool` raises `ValueError`.
   - `warning_buffer_bps` at `-1`, `10_001`, or `bool` raises `ValueError`.
   - Boundary valid values (`maintenance_bps=1`, `10_000`; `warning_buffer_bps=0`, `10_000`) succeed.
4. **Evaluation Scenarios:**
   - Multi-asset `HEALTHY` portfolio (`USD` + `AAPL`).
   - `WARNING` band portfolio (`UST` between required margin and warning threshold).
   - `LIQUIDATE` portfolio (`CRYPTO` below required margin with exact `shortfall_cents`).
   - Zero loan and empty positions `()` -> `HEALTHY`, all zeros.
   - Integer truncation boundary (`10_001` `CORP_BOND` vs `24_003` loan at `3_333` bps) -> exact equality, no float drift.
   - Boundary `effective_collateral_cents == required_margin_cents` with `warning_buffer_bps > 0` -> `WARNING`.
   - Boundary `effective_collateral_cents == warning_threshold_cents` -> `HEALTHY`.
   - Negative `loan_cents` (`-1`) raises `ValueError`.