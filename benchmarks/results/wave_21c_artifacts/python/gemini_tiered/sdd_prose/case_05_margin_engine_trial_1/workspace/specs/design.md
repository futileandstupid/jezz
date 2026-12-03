# Design Document: Margin Policy Evaluation Engine (`margin_engine`)

## 1. Architecture & Module Layout

The `margin_engine` package is structured as a minimal, cohesive, two-module domain library targeting **Python 3.14** with zero floating-point arithmetic and strict Pydantic v2 boundary validation.

```
src/
  margin_engine/
    __init__.py          # Package marker (optional re-exports of public contracts and evaluator)
    contracts.py         # Data contracts: StrEnums and Pydantic BaseModels
    evaluator.py         # Lookup table and MarginPolicyEvaluator domain service
tests/
  test_margin_engine.py  # Pytest unit test suite covering REQ-01 through REQ-15
```

### Architectural Principles
- **Single Responsibility (Article VI)**: `contracts.py` owns immutable-schema data validation and serialization; `evaluator.py` owns collateral weighting and margin threshold evaluation.
- **Exact Integer Arithmetic (Article III)**: All monetary values are represented in integer cents (`int`) and all rates/haircuts in integer basis points (`1 bps = 1 / 10_000`). Floor division (`// 10_000`) is applied per position and per threshold calculation using Python's arbitrary-precision `int`, preventing both floating-point drift and integer overflow.
- **Strict Input Containment (Article IV & V)**: Pydantic models enforce `ConfigDict(extra="forbid")` to reject unexpected JSON fields at the boundary; `MarginPolicyEvaluator` validates constructor and method arguments eagerly and raises descriptive `ValueError` exceptions without swallowing errors.
- **Table-Driven Dispatch (Article VI)**: Asset-class collateral weights are resolved via a dictionary lookup table (`COLLATERAL_WEIGHT_BPS`) rather than `if/elif` chains.

### Data Flow

```text
JSON / Python Inputs
        │
        ▼
CollateralPosition (Pydantic validation: types, market_value_cents >= 0, extra="forbid")
        │
        ▼
MarginPolicyEvaluator(maintenance_bps, warning_buffer_bps=0)
  ├── __init__: validates 1 <= maintenance_bps <= 10_000, 0 <= warning_buffer_bps <= 10_000
  └── evaluate(positions, loan_cents):
        1. Validate loan_cents >= 0
        2. Weight each position via COLLATERAL_WEIGHT_BPS[p.asset_class]
        3. Compute required_margin_cents & warning_threshold_cents via integer // 10_000
        4. Compute shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
        5. Classify status (LIQUIDATE | WARNING | HEALTHY)
        │
        ▼
MarginSnapshot (Pydantic model: extra="forbid")
```

---

## 2. Exact Public Types, Enums, Constants, and Signatures

### 2.1 `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps (100%)
    TREASURY = "treasury"    # 9_500 bps  (95%)
    CORP_BOND = "corp_bond"  # 8_000 bps  (80%)
    EQUITY = "equity"        # 7_000 bps  (70%)
    CRYPTO = "crypto"        # 4_000 bps  (40%)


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

#### Contract Notes
- `AssetClass` (REQ-01) and `MarginStatus` (REQ-02) subclass `enum.StrEnum`, serializing directly to their canonical lowercase string values in JSON.
- `CollateralPosition` (REQ-03) enforces `market_value_cents >= 0` via `Field(ge=0)` and rejects unknown fields via `ConfigDict(extra="forbid")`.
- `MarginSnapshot` (REQ-04) enforces exact integer cent fields, a `MarginStatus` enum value, and rejects unknown fields via `ConfigDict(extra="forbid")`.

### 2.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000

COLLATERAL_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


class MarginPolicyEvaluator:
    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None:
        ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        ...
```

#### Evaluator State & Cohesion
- `MarginPolicyEvaluator` stores only its validated policy parameters (`self._maintenance_bps: int` and `self._warning_buffer_bps: int`).
- No unrelated stateless utility methods are attached to the class (Article VI).
- `COLLATERAL_WEIGHT_BPS` is a module-level lookup table covering every member of `AssetClass` (REQ-07).

---

## 3. Algorithms & Mathematical Specification

All arithmetic uses exact Python `int` multiplication followed by integer floor division (`// 10_000`). No `float`, `Decimal` conversion, or `/` (true division) is used.

### 3.1 Effective Collateral Calculation (REQ-09)
Given `positions: tuple[CollateralPosition, ...]`: 

```python
effective_collateral_cents = sum(
    (position.market_value_cents * COLLATERAL_WEIGHT_BPS[position.asset_class]) // 10_000
    for position in positions
)
```

- **Per-position flooring**: Each position's weighted contribution is floored to integer cents before summation, matching REQ-09 (`sum((p.market_value_cents * bps) // 10_000 for p in positions)`).
- **Empty portfolio**: `sum(...)` over an empty tuple `()` returns `0`.
- **Complexity**: $O(N)$ time where $N = \text{len}(\text{positions})$, $O(1)$ auxiliary space.

### 3.2 Margin Thresholds Calculation (REQ-10)
Given `loan_cents: int`, `self._maintenance_bps: int`, and `self._warning_buffer_bps: int`:

```python
required_margin_cents = (loan_cents * self._maintenance_bps) // 10_000
warning_threshold_cents = (
    loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
) // 10_000
```

- Because `self._maintenance_bps >= 1`, `self._warning_buffer_bps >= 0`, and `loan_cents >= 0`, it is mathematically guaranteed that `0 <= required_margin_cents <= warning_threshold_cents`.
- Note that `self._maintenance_bps + self._warning_buffer_bps` can reach up to `20_000` bps (200% collateralization warning threshold), which is valid when `maintenance_bps = 10_000` and `warning_buffer_bps = 10_000`.
- When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, eliminating the warning band.
- When `loan_cents == 0`, both `required_margin_cents` and `warning_threshold_cents` equal `0`.

### 3.3 Shortfall Calculation (REQ-11)

```python
shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
```

- `shortfall_cents` is strictly non-negative (`>= 0`).
- `shortfall_cents > 0` if and only if `effective_collateral_cents < required_margin_cents` (i.e., `MarginStatus.LIQUIDATE`).

### 3.4 Status Classification (REQ-12, REQ-13, REQ-14)

```python
if effective_collateral_cents < required_margin_cents:
    status = MarginStatus.LIQUIDATE
elif effective_collateral_cents < warning_threshold_cents:
    status = MarginStatus.WARNING
else:
    status = MarginStatus.HEALTHY
```

#### Boundary Verification
| Condition | `status` | `shortfall_cents` |
| :--- | :--- | :--- |
| `effective < required` | `MarginStatus.LIQUIDATE` | `required - effective` (`> 0`) |
| `effective == required` and `required < warning` | `MarginStatus.WARNING` | `0` |
| `required < effective < warning` | `MarginStatus.WARNING` | `0` |
| `effective == warning` (including `warning_buffer_bps == 0` where `effective == required`) | `MarginStatus.HEALTHY` | `0` |
| `effective > warning` | `MarginStatus.HEALTHY` | `0` |
| `positions == ()` and `loan_cents == 0` (`0 == 0 == 0`) | `MarginStatus.HEALTHY` | `0` |

---

## 4. Validation & Error-Handling Behavior

All invalid inputs fail fast with explicit, descriptive exceptions; no exceptions are silently caught or suppressed.

| Layer | Invalid Condition | Exception Type | Message / Behavior |
| :--- | :--- | :--- | :--- |
| `CollateralPosition` | `market_value_cents < 0` | `pydantic.ValidationError` | Enforced by `Field(ge=0)` (REQ-03). |
| `CollateralPosition` | Invalid `asset_class` string/value | `pydantic.ValidationError` | Enforced by `AssetClass` `StrEnum` (REQ-01, REQ-03). |
| `CollateralPosition` | Unexpected extra field in dict/JSON | `pydantic.ValidationError` | Enforced by `ConfigDict(extra="forbid")` (REQ-03). |
| `MarginSnapshot` | Unexpected extra field in dict/JSON | `pydantic.ValidationError` | Enforced by `ConfigDict(extra="forbid")` (REQ-04). |
| `MarginPolicyEvaluator.__init__` | `maintenance_bps < 1` or `maintenance_bps > 10_000` (or `isinstance(maintenance_bps, bool)`) | `ValueError` | Descriptive message stating `maintenance_bps` must be an integer in `1..10_000` (REQ-05). |
| `MarginPolicyEvaluator.__init__` | `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` (or `isinstance(warning_buffer_bps, bool)`) | `ValueError` | Descriptive message stating `warning_buffer_bps` must be an integer in `0..10_000` (REQ-06). |
| `MarginPolicyEvaluator.evaluate` | `loan_cents < 0` (or `isinstance(loan_cents, bool)`) | `ValueError` | Descriptive message stating `loan_cents` must be a non-negative integer (REQ-08). |

> **Note on `bool` rejection**: In Python, `bool` is a subclass of `int` (`isinstance(True, int) is True`). Guarding `isinstance(val, bool) or not isinstance(val, int)` alongside range checks ensures booleans cannot accidentally pass as `0` or `1` basis points or cents.

---

## 5. Verification & Test Strategy (`tests/test_margin_engine.py`)

Unit tests authored with `pytest` will provide complete coverage of REQ-01 through REQ-15 and all acceptance scenarios:

1. **Contract Validation Tests (REQ-01..04)**:
   - Enum member names and exact string values for `AssetClass` and `MarginStatus`.
   - Valid `CollateralPosition` and `MarginSnapshot` instantiation and JSON round-tripping (`model_validate_json` / `model_dump_json`).
   - Rejection of negative `market_value_cents`, unknown `asset_class`, and extra JSON fields (`extra="forbid"`) raising `pydantic.ValidationError`.
2. **Configuration Validation Tests (REQ-05..07)**:
   - Boundary acceptance: `maintenance_bps` at `1` and `10_000`; `warning_buffer_bps` at `0` and `10_000`.
   - Rejection with `ValueError`: `maintenance_bps` at `0`, `-1`, `10_001`; `warning_buffer_bps` at `-1`, `10_001`.
   - Verification that `COLLATERAL_WEIGHT_BPS` maps all five `AssetClass` members to their exact basis-point weights.
3. **Valuation & Classification Tests (REQ-08..14)**:
   - Individual collateral weighting for each `AssetClass` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`).
   - Multi-asset portfolio evaluation (`HEALTHY`, `WARNING`, `LIQUIDATE` scenarios from Section 5 of `spec.md`).
   - Exact integer floor-division precision test (`market_value_cents = 10_001`, `CORP_BOND`, `maintenance_bps = 3_333`, `loan_cents = 10_001`) verifying exact truncation and zero floating-point drift.
   - Boundary equality tests: `effective == required` (with `warning_buffer_bps > 0` -> `WARNING`; with `warning_buffer_bps == 0` -> `HEALTHY`), `effective == warning_threshold` -> `HEALTHY`, `effective == required - 1` -> `LIQUIDATE` with `shortfall_cents == 1`.
   - Edge cases: `positions = ()` with `loan_cents = 0` (`HEALTHY`), `positions = ()` with `loan_cents > 0` (`LIQUIDATE`), `loan_cents < 0` raising `ValueError`.
