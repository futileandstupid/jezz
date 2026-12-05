# Design Document: Margin Policy Engine (`margin_engine`)

## 1. Architecture Overview

`margin_engine` is a self-contained Python 3.14 library providing deterministic, exact integer-cent collateral valuation and margin status classification. The architecture separates immutable domain contracts from policy evaluation logic across two focused modules, backed by a comprehensive `pytest` suite.

### Package & File Layout

```
src/
  margin_engine/
    __init__.py        # Package exports for public contracts and evaluator
    contracts.py       # StrEnum definitions and strict, frozen Pydantic v2 models
    evaluator.py       # Asset-class BPS lookup table and MarginPolicyEvaluator
tests/
  test_margin_engine.py # Unit tests covering normal flows, boundaries, and validation errors
```

### Architectural Principles

1. **Specification Primacy**: All module paths, enum members, model fields, `ConfigDict` settings, and method signatures match `spec.md` verbatim.
2. **Strict Boundary Validation**: External inputs are validated at model construction via Pydantic v2 (`extra="forbid"`, `frozen=True`, `Field(ge=0)`) and at evaluator entrypoints via explicit integer/range checks that reject `bool` and non-`int` values.
3. **Exact Integer Arithmetic**: Every monetary calculation operates exclusively on Python arbitrary-precision `int` values in cents and basis points (`10_000` bps = 100%). No `float` values or floating-point division (`/`) are used anywhere.
4. **Cohesive, Table-Driven Design**: Asset-class haircuts are resolved via an O(1) dictionary lookup (`ASSET_CLASS_BPS`) rather than `if/elif` branching. `MarginPolicyEvaluator` encapsulates only policy thresholds and margin evaluation.

### Component Interaction Flow

```text
Caller
  │
  ├─ constructs CollateralPosition(...)  ──► Pydantic validates symbol, AssetClass,
  │                                          market_value_cents >= 0, extra="forbid"
  │
  ├─ constructs MarginPolicyEvaluator(maintenance_bps, warning_buffer_bps=0)
  │                                      ──► Validates strict int & BPS ranges
  │
  └─ calls evaluator.evaluate(positions, loan_cents)
        │
        ├─ Validates loan_cents (strict int, >= 0)
        ├─ Sums per-position effective collateral via ASSET_CLASS_BPS lookup + // 10_000
        ├─ Computes required_margin_cents and warning threshold via // 10_000
        ├─ Computes shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
        ├─ Classifies MarginStatus (LIQUIDATE / WARNING / HEALTHY)
        └─ Returns immutable MarginSnapshot
```

---

## 2. Public Module, Type, Enum, and Function Definitions

### 2.1 `src/margin_engine/contracts.py`

Defines all domain enums and immutable data transfer models.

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
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

#### Contract Details
- `AssetClass` (REQ-01) and `MarginStatus` (REQ-02) subclass `enum.StrEnum` for JSON-friendly string serialization and exact membership validation.
- `CollateralPosition` (REQ-03, REQ-05, REQ-06) enforces `market_value_cents >= 0`, immutability (`frozen=True`), and rejects unknown fields (`extra="forbid"`).
- `MarginSnapshot` (REQ-04, REQ-05) captures the evaluation result as an immutable, strict Pydantic model.

### 2.2 `src/margin_engine/evaluator.py`

Defines the basis-point weighting lookup table and the `MarginPolicyEvaluator` class.

```python
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000

ASSET_CLASS_BPS: dict[AssetClass, int] = {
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

#### Internal Validation Helper
A module-private helper `_validate_strict_int(name: str, value: object, *, min_value: int, max_value: int | None = None) -> int` centralizes integer validation across `__init__` and `evaluate`:
- Rejects `bool` explicitly (`isinstance(value, bool)`) because `bool` is a subclass of `int` in Python.
- Rejects any non-`int` value (`not isinstance(value, int)`).
- Enforces `value >= min_value` and (when provided) `value <= max_value`.
- Raises a descriptive `ValueError` naming the offending parameter and constraint.

### 2.3 `src/margin_engine/__init__.py`

Re-exports the public API (`AssetClass`, `CollateralPosition`, `MarginSnapshot`, `MarginStatus`, `ASSET_CLASS_BPS`, `MarginPolicyEvaluator`) for convenient package-level imports while keeping canonical module paths `margin_engine.contracts` and `margin_engine.evaluator` intact.

---

## 3. Algorithms & Mathematical Specification

All arithmetic uses exact Python integer multiplication and floor division (`//`) with denominator `BPS_DENOMINATOR = 10_000`.

### 3.1 Effective Collateral Calculation (REQ-11, REQ-12)

Given `positions: tuple[CollateralPosition, ...]`:

```python
effective_collateral_cents = sum(
    (position.market_value_cents * ASSET_CLASS_BPS[position.asset_class]) // BPS_DENOMINATOR
    for position in positions
)
```

- **Per-position floor division**: Each position's weighted value is floored to integer cents *before* summation. For example, two `TREASURY` positions of `1` cent each contribute `(1 * 9_500) // 10_000 = 0` each, yielding `0` total effective collateral.
- **Empty portfolio**: `sum(...)` over an empty tuple evaluates to `0`.
- **Complexity**: $O(N)$ time where $N = \text{len}(\text{positions})$, $O(1)$ auxiliary space.

### 3.2 Required Margin & Warning Threshold (REQ-13, REQ-14)

Given validated `loan_cents >= 0`, `maintenance_bps`, and `warning_buffer_bps`:

```python
required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
warning_threshold_cents = (
    loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
) // BPS_DENOMINATOR
```

- Because `warning_buffer_bps >= 0` and `loan_cents >= 0`, the invariant `warning_threshold_cents >= required_margin_cents >= 0` always holds.
- Note that `maintenance_bps + warning_buffer_bps` may exceed `10_000` (e.g., `maintenance_bps = 8_000`, `warning_buffer_bps = 3_000` -> `11_000` bps = 110% warning threshold), which is naturally supported by exact integer arithmetic.

### 3.3 Shortfall Calculation (REQ-15)

```python
shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
```

- Strictly non-negative (`shortfall_cents >= 0`).
- Strictly positive if and only if `effective_collateral_cents < required_margin_cents` (i.e., `status == MarginStatus.LIQUIDATE`).

### 3.4 Margin Status Classification (REQ-16, REQ-17, REQ-18)

```python
if effective_collateral_cents < required_margin_cents:
    status = MarginStatus.LIQUIDATE
elif effective_collateral_cents < warning_threshold_cents:
    status = MarginStatus.WARNING
else:
    status = MarginStatus.HEALTHY
```

#### Boundary Analysis
| Condition | `shortfall_cents` | `status` |
|---|---|---|
| `effective < required` | `required - effective > 0` | `MarginStatus.LIQUIDATE` |
| `required <= effective < warn` | `0` | `MarginStatus.WARNING` |
| `effective >= warn` | `0` | `MarginStatus.HEALTHY` |

- When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, so the `elif` condition `effective < warn` is never satisfied when `effective >= required`. Thus, `effective == required` resolves directly to `MarginStatus.HEALTHY`.
- When `loan_cents == 0`, both `required_margin_cents` and `warning_threshold_cents` are `0`. Since `effective_collateral_cents >= 0`, `status` is always `MarginStatus.HEALTHY` and `shortfall_cents == 0`.

---

## 4. Error Handling & Input Containment

No exceptions are swallowed. Every invalid input raises a descriptive, deterministic exception:

| Layer | Invalid Condition | Exception Type | Message / Behavior |
|---|---|---|---|
| `CollateralPosition` | `market_value_cents < 0` | `pydantic.ValidationError` | Field constraint `ge=0` violation |
| `CollateralPosition` | Unknown `asset_class` value | `pydantic.ValidationError` | Invalid `AssetClass` enum value |
| `CollateralPosition` / `MarginSnapshot` | Unexpected extra field(s) | `pydantic.ValidationError` | `extra="forbid"` violation |
| `CollateralPosition` / `MarginSnapshot` | Attribute mutation after creation | `pydantic.ValidationError` | `frozen=True` immutability violation |
| `MarginPolicyEvaluator.__init__` | `maintenance_bps` is `bool`, non-`int`, `< 1`, or `> 10_000` | `ValueError` | Descriptive message stating `maintenance_bps` must be an integer between 1 and 10_000 |
| `MarginPolicyEvaluator.__init__` | `warning_buffer_bps` is `bool`, non-`int`, `< 0`, or `> 10_000` | `ValueError` | Descriptive message stating `warning_buffer_bps` must be an integer between 0 and 10_000 |
| `MarginPolicyEvaluator.evaluate` | `loan_cents` is `bool`, non-`int`, or `< 0` | `ValueError` | Descriptive message stating `loan_cents` must be a non-negative integer |
| `MarginPolicyEvaluator.evaluate` | Unrecognized `AssetClass` not in `ASSET_CLASS_BPS` | `ValueError` | Descriptive message naming the unsupported asset class (defensive guard if a forged object bypasses Pydantic) |

---

## 5. Verification & Testing Strategy (`tests/test_margin_engine.py`)

Unit tests authored with `pytest` will verify all EARS requirements (REQ-01 through REQ-18) and acceptance scenarios:

1. **Contract & Schema Validation Tests**:
   - Exact enum members and string values for `AssetClass` and `MarginStatus`.
   - `CollateralPosition` accepts `market_value_cents == 0` and positive integers; rejects `market_value_cents < 0`, invalid `asset_class`, and extra fields with `ValidationError`.
   - `MarginSnapshot` rejects extra fields and attribute mutation (`frozen=True`) with `ValidationError`.
2. **Evaluator Configuration & Input Validation Tests**:
   - `maintenance_bps` boundary acceptance (`1`, `10_000`) and rejection (`0`, `-1`, `10_001`, `True`, `False`, `8000.0`, `"8000"`) raising `ValueError`.
   - `warning_buffer_bps` default (`0`), boundary acceptance (`0`, `10_000`), and rejection (`-1`, `10_001`, `True`, `False`, `500.0`) raising `ValueError`.
   - `loan_cents` rejection (`-1`, `True`, `False`, `100.0`) raising `ValueError`.
3. **Valuation & Classification Scenarios**:
   - All five `AssetClass` lookup weights (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) verified individually and in multi-asset portfolios.
   - Healthy, warning, and liquidation portfolios matching every acceptance scenario in `spec.md`.
   - Exact boundary equality at `effective == required_margin_cents` (`WARNING` when buffer > 0, `HEALTHY` when buffer == 0) and `effective == warning_threshold_cents` (`HEALTHY`).
   - Per-position integer floor division without float drift (e.g., two 1-cent `TREASURY` positions summing to `0`, and large integer cent values exceeding IEEE-754 `float64` exact precision `2**53`).
   - Empty portfolio with `loan_cents == 0` (`HEALTHY`) vs `loan_cents > 0` (`LIQUIDATE` with full shortfall).
