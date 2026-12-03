# Design Document: Margin Policy Engine (`margin_engine`)

## 1. Architecture Overview

The `margin_engine` package implements a deterministic, integer-cent collateral valuation and margin health evaluation engine targeting Python 3.14 and Pydantic v2. The architecture separates domain data contracts from evaluation policy logic to maintain single responsibility (Constitution Article VI) and strict specification fidelity (Article I).

### Package & File Layout

```
src/
└── margin_engine/
    ├── __init__.py       # Optional package re-exports of public contracts and evaluator
    ├── contracts.py      # Domain StrEnums and Pydantic BaseModels
    └── evaluator.py      # Haircut lookup table and MarginPolicyEvaluator
tests/
└── test_margin_engine.py # Comprehensive pytest suite covering REQ-01..REQ-17
```

### Component Dependencies

```text
contracts.py (AssetClass, MarginStatus, CollateralPosition, MarginSnapshot)
      ▲
      │ imports
evaluator.py (ASSET_CLASS_WEIGHT_BPS, MarginPolicyEvaluator)
      ▲
      │ tested by
tests/test_margin_engine.py
```

- `contracts.py` has zero internal dependencies and depends only on Python's standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`, `Field`).
- `evaluator.py` depends only on `margin_engine.contracts` and performs pure, side-effect-free integer calculations.
- No floating-point (`float`), I/O, database, or filesystem operations exist in the engine.

---

## 2. Exact Public Definitions

### 2.1 `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"          # 10_000 bps
    TREASURY = "treasury"  #  9_500 bps
    CORP_BOND = "corp_bond"#  8_000 bps
    EQUITY = "equity"      #  7_000 bps
    CRYPTO = "crypto"      #  4_000 bps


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

#### Contract Design Notes
- **`AssetClass` & `MarginStatus`**: Subclass `enum.StrEnum` so enum members serialize cleanly as strings while enforcing closed-set membership (`REQ-01`, `REQ-02`).
- **`CollateralPosition`**: Enforces `extra="forbid"` via `ConfigDict` to reject unexpected fields and `Field(ge=0)` on `market_value_cents` to reject negative market values with a Pydantic `ValidationError` (`REQ-03`, `REQ-04`).
- **`MarginSnapshot`**: Enforces `extra="forbid"` and captures the exact integer-cent evaluation outputs alongside the computed `MarginStatus` (`REQ-05`).

### 2.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: int = 10_000

ASSET_CLASS_WEIGHT_BPS: dict[AssetClass, int] = {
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

#### Evaluator Design Notes
- **`ASSET_CLASS_WEIGHT_BPS`**: Module-level lookup table mapping every `AssetClass` member to its exact basis-point collateral weight (`REQ-06`). Avoids `if/elif` chains per Constitution Article VI.
- **Instance State**: `MarginPolicyEvaluator` stores validated `_maintenance_bps: int` and `_warning_buffer_bps: int` as private attributes. No unrelated stateless helper methods are attached to the class.
- **`warning_buffer_bps` Default**: Defaults to `0` when omitted (`REQ-09`).

---

## 3. Algorithms & Mathematical Specification

All monetary and threshold computations use exact Python arbitrary-precision integer arithmetic (`int`) with floor division (`// 10_000`). Floating-point arithmetic is strictly prohibited (Constitution Article III).

### 3.1 Effective Collateral Calculation (`REQ-11`)

For each `position` in `positions`:
1. Look up `weight_bps = ASSET_CLASS_WEIGHT_BPS[position.asset_class]` in $O(1)$ time.
2. Compute the position's effective collateral via integer floor division:
   ```python
   (position.market_value_cents * weight_bps) // 10_000
   ```
3. Sum all per-position effective values:
   ```python
   eff = sum(
       (p.market_value_cents * ASSET_CLASS_WEIGHT_BPS[p.asset_class]) // 10_000
       for p in positions
   )
   ```

Per-position truncation guarantees deterministic, conservative valuation and prevents rounding inflation across small positions (e.g., two 1-cent Treasury positions each yield `(1 * 9_500) // 10_000 == 0`, summing to `0`).

### 3.2 Thresholds & Shortfall (`REQ-12`, `REQ-13`)

Given `loan_cents >= 0`, `maintenance_bps` in `[1, 10_000]`, and `warning_buffer_bps` in `[0, 10_000]`:

```python
req = (loan_cents * self._maintenance_bps) // 10_000
warn = (loan_cents * (self._maintenance_bps + self._warning_buffer_bps)) // 10_000
shortfall = max(0, req - eff)
```

Note: Since `warning_buffer_bps >= 0` and `loan_cents >= 0`, the invariant `warn >= req >= 0` always holds. When `warning_buffer_bps == 0`, `warn == req`.

### 3.3 Margin Status Classification (`REQ-14`, `REQ-15`, `REQ-16`)

```python
if eff < req:
    status = MarginStatus.LIQUIDATE
elif eff < warn:
    status = MarginStatus.WARNING
else:
    status = MarginStatus.HEALTHY
```

| Condition | `shortfall_cents` | `status` |
| --- | --- | --- |
| `eff < req` | `req - eff` (> 0) | `MarginStatus.LIQUIDATE` |
| `req <= eff < warn` | `0` | `MarginStatus.WARNING` |
| `eff >= warn` (includes `warning_buffer_bps == 0` and `eff == req`) | `0` | `MarginStatus.HEALTHY` |

### 3.4 Complexity
- **Time Complexity**: $O(N)$ where $N = \text{len}(\text{positions})$, with $O(1)$ hash lookup per position.
- **Space Complexity**: $O(1)$ auxiliary memory (generator expression in `sum(...)`).
- **Bounded Execution**: Single finite linear pass over `positions`; no recursion or unbounded loops (Constitution Article V).

---

## 4. Validation & Error-Handling Behavior

All validation failures raise descriptive `ValueError` (or Pydantic `ValidationError`, which subclasses `ValueError`). No exceptions are silently swallowed.

### 4.1 Strict Integer Helper

Because `bool` is a subclass of `int` in Python (`isinstance(True, int) is True`), integer parameter validation explicitly rejects booleans:

```python
def _validate_int_range(
    name: str,
    value: int,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if value < min_value or (max_value is not None and value > max_value):
        if max_value is None:
            raise ValueError(f"{name} must be >= {min_value}, got {value}")
        raise ValueError(f"{name} must be between {min_value} and {max_value}, got {value}")
    return value
```

### 4.2 Error Conditions Matrix

| Entry Point | Invalid Input | Exception Raised | Requirement |
| --- | --- | --- | --- |
| `CollateralPosition(...)` | `market_value_cents < 0` | `pydantic.ValidationError` | `REQ-04` |
| `CollateralPosition(...)` | Unexpected extra field(s) | `pydantic.ValidationError` | `REQ-03`, `REQ-04` |
| `CollateralPosition(...)` | Invalid `asset_class` value | `pydantic.ValidationError` | `REQ-01`, `REQ-03` |
| `MarginSnapshot(...)` | Unexpected extra field(s) | `pydantic.ValidationError` | `REQ-05` |
| `MarginPolicyEvaluator.__init__` | `maintenance_bps` not `int`, is `bool`, `< 1`, or `> 10_000` | `ValueError` | `REQ-07` |
| `MarginPolicyEvaluator.__init__` | `warning_buffer_bps` not `int`, is `bool`, `< 0`, or `> 10_000` | `ValueError` | `REQ-08` |
| `MarginPolicyEvaluator.evaluate` | `loan_cents` not `int`, is `bool`, or `< 0` | `ValueError` | `REQ-10` |

---

## 5. Verification Strategy (`tests/test_margin_engine.py`)

Unit tests in `tests/test_margin_engine.py` will validate every requirement (`REQ-01`..`REQ-17`) and acceptance scenario:

1. **Contract & Enum Tests**:
   - Exact string values and members of `AssetClass` and `MarginStatus`.
   - `CollateralPosition` accepts `market_value_cents == 0` and positive integers; rejects negative values and unexpected extra fields with `ValidationError`.
   - `MarginSnapshot` rejects unexpected extra fields with `ValidationError`.
2. **Haircut Lookup Tests**:
   - Parameterized test verifying each `AssetClass` applies its exact basis-point weight (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`).
3. **Evaluation & Status Transition Tests**:
   - Healthy multi-asset portfolio scenario.
   - Warning zone scenario (`req <= eff < warn`, `shortfall_cents == 0`).
   - Liquidation zone scenario (`eff < req`, `shortfall_cents == req - eff`).
   - Per-position integer floor truncation scenario (e.g., two 1-cent Treasury positions).
   - Exact boundary equalities: `eff == req` (with `warning_buffer_bps > 0` -> `WARNING`; with `warning_buffer_bps == 0` -> `HEALTHY`) and `eff == warn` -> `HEALTHY`.
   - Default `warning_buffer_bps=0` behavior.
   - Empty portfolio `()` with `loan_cents == 0` (`HEALTHY`) and `loan_cents > 0` (`LIQUIDATE`).
   - Large integer cent values verifying exact arbitrary-precision arithmetic without float precision loss.
4. **Invalid Input & Boundary Rejection Tests**:
   - `maintenance_bps` values: `0`, `-1`, `10_001`, `True`, `False`, `5000.0`, `"5000"` -> `ValueError`.
   - `warning_buffer_bps` values: `-1`, `10_001`, `True`, `False`, `500.0` -> `ValueError`.
   - `loan_cents` values: `-1`, `True`, `False`, `100.5` -> `ValueError`.

---

## 6. Constitutional Compliance Checklist

- **Article I (Specification Primacy)**: All module paths, class/enum names, field names, constant names, and method signatures match `spec.md` verbatim.
- **Article II (Type Safety & Data Modeling)**: Python 3.14 type annotations on all functions, methods, and module constants; Pydantic v2 `BaseModel` and `enum.StrEnum` used for all domain contracts.
- **Article III (Exact Financial & Integer Arithmetic)**: Exclusively integer multiplication and floor division (`// 10_000`); zero floating-point operations.
- **Article IV (Security & Input Containment)**: `ConfigDict(extra="forbid")` rejects unexpected fields on all Pydantic models; strict type/range checks guard all numeric inputs.
- **Article V (Fault Handling & Bounded Execution)**: Descriptive `ValueError` / `ValidationError` raised on all invalid inputs; single finite linear pass over positions.
- **Article VI (Cohesion & Clean Control Flow)**: `ASSET_CLASS_WEIGHT_BPS` lookup table replaces `if/elif` chains; `MarginPolicyEvaluator` focuses solely on margin evaluation.
- **Article VII (Verification & Task Completion)**: Full `pytest` suite planned in `tests/test_margin_engine.py` covering normal flows, boundaries, and error cases.
