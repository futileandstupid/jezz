# design.md
# Architecture & Design: Margin Policy Engine

## 1. Overview & Governance Alignment

The Margin Policy Engine evaluates portfolio collateral health against a loan balance using exact integer cent arithmetic (no floating-point operations) and strict Pydantic v2 contract validation. Target runtime is **Python 3.14**.

- **Article II (Type Safety & Data Modeling)**: All public functions and methods carry explicit type annotations. Domain records use `pydantic.BaseModel` and `enum.StrEnum`.
- **Article III (Exact Financial & Integer Arithmetic)**: All basis-point (`bps`) scaling uses floor integer division (`// 10_000`) on integer cents.
- **Article IV (Security & Input Containment)**: Models configure `extra="forbid"` to reject unexpected fields.
- **Article V (Fault Handling)**: Invalid configuration parameters or negative loan values raise descriptive `ValueError` exceptions immediately.
- **Article VI (Cohesion & Clean Control Flow)**: Asset-class weights are resolved via a module-level lookup table rather than `if/elif` branching.

---

## 2. Module Architecture

```
src/
  margin_engine/
    __init__.py
    contracts.py    # StrEnums (AssetClass, MarginStatus) and immutable Pydantic models
    evaluator.py    # Asset-class bps lookup table and MarginPolicyEvaluator
tests/
  test_margin_engine.py  # pytest unit tests covering all EARS requirements & edge cases
```

### Dependency Direction
`tests/test_margin_engine.py` -> `margin_engine.evaluator` -> `margin_engine.contracts`

No circular dependencies exist; `contracts.py` depends only on `enum` and `pydantic`.

---

## 3. Detailed Component & Type Definitions

### 3.1 `src/margin_engine/contracts.py`

Defines the domain enumerations and immutable data models.

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps
    TREASURY = "treasury"    #  9_500 bps
    CORP_BOND = "corp_bond"  #  8_000 bps
    EQUITY = "equity"        #  7_000 bps
    CRYPTO = "crypto"        #  4_000 bps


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

#### Contract Invariants
- `AssetClass` and `MarginStatus` use `StrEnum` with exact lowercase string values (`REQ-1`, `REQ-2`).
- `CollateralPosition` enforces `market_value_cents >= 0` and rejects unexpected fields via `extra="forbid"` (`REQ-3`).
- `MarginSnapshot` is immutable (`frozen=True`) and rejects unexpected fields (`REQ-4`).

---

### 3.2 `src/margin_engine/evaluator.py`

Defines the basis-point lookup table and the `MarginPolicyEvaluator` class.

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
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

---

## 4. Algorithms & Evaluation Logic

### 4.1 Initialization (`MarginPolicyEvaluator.__init__`)
1. Validate `maintenance_bps`: must be an `int` (and not `bool`) within `[1, 10_000]`. Otherwise raise `ValueError` (`REQ-5`).
2. Validate `warning_buffer_bps`: must be an `int` (and not `bool`) within `[0, 10_000]`. Otherwise raise `ValueError` (`REQ-5`).
3. Store `self.maintenance_bps = maintenance_bps` and `self.warning_buffer_bps = warning_buffer_bps`.

### 4.2 Margin Evaluation (`MarginPolicyEvaluator.evaluate`)
Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Loan Validation (`REQ-6`)**:
   - If `isinstance(loan_cents, bool)` or `not isinstance(loan_cents, int)` or `loan_cents < 0`, raise `ValueError("loan_cents must be a non-negative integer")`.

2. **Effective Collateral Calculation (`REQ-7`)**:
   - For each `position` in `positions`, look up `weight_bps = ASSET_CLASS_WEIGHT_BPS[position.asset_class]`.
   - Compute each position's contribution using floor integer division:
     `contribution_cents = (position.market_value_cents * weight_bps) // 10_000`
   - Sum all contributions into `effective_collateral_cents` (defaults to `0` when `positions` is empty).

3. **Threshold Calculations (`REQ-8`)**:
   - `required_margin_cents = (loan_cents * self.maintenance_bps) // 10_000`
   - `warn_threshold_cents = (loan_cents * (self.maintenance_bps + self.warning_buffer_bps)) // 10_000`

4. **Shortfall Calculation (`REQ-9`)**:
   - `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`

5. **Status Classification (`REQ-10`, `REQ-11`, `REQ-12`)**:
   - If `effective_collateral_cents < required_margin_cents` -> `MarginStatus.LIQUIDATE`
   - Else if `effective_collateral_cents < warn_threshold_cents` -> `MarginStatus.WARNING`
   - Else -> `MarginStatus.HEALTHY`

6. **Return Snapshot**:
   - Construct and return `MarginSnapshot(effective_collateral_cents=..., required_margin_cents=..., shortfall_cents=..., status=...)`.

---

## 5. Error-Handling Behavior

| Condition | Trigger Point | Exception Type | Behavior |
|---|---|---|---|
| `maintenance_bps < 1` or `> 10_000` (or `bool`/non-`int`) | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid range `[1, 10_000]` |
| `warning_buffer_bps < 0` or `> 10_000` (or `bool`/non-`int`) | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid range `[0, 10_000]` |
| `loan_cents < 0` (or `bool`/non-`int`) | `MarginPolicyEvaluator.evaluate` | `ValueError` | Descriptive message stating `loan_cents` must be `>= 0` |
| `market_value_cents < 0` | `CollateralPosition(...)` | `pydantic.ValidationError` (`ValueError` subclass) | Rejected by `Field(ge=0)` |
| Unexpected field on model | `CollateralPosition(...)` / `MarginSnapshot(...)` | `pydantic.ValidationError` (`ValueError` subclass) | Rejected by `ConfigDict(extra="forbid")` |
| Mutation attempt on snapshot/position | Attribute assignment | `pydantic.ValidationError` | Rejected by `ConfigDict(frozen=True)` |

---

## 6. Verification Plan (`tests/test_margin_engine.py`)

Unit tests using `pytest` will verify:
1. **Enum & Contract Integrity**: Exact `AssetClass` and `MarginStatus` values, rejection of negative `market_value_cents`, rejection of extra fields, and immutability of `MarginSnapshot`.
2. **Configuration Validation**: Boundary checks for `maintenance_bps` (`0`, `1`, `10_000`, `10_001`) and `warning_buffer_bps` (`-1`, `0`, `10_000`, `10_001`), plus negative `loan_cents` (`-1`).
3. **Healthy Portfolio**: Mixed `CASH` + `EQUITY` positions above `warn_threshold_cents` -> `HEALTHY`, `shortfall_cents == 0`.
4. **Warning Band**: `CORP_BOND` position between `required_margin_cents` and `warn_threshold_cents` -> `WARNING`, `shortfall_cents == 0`.
5. **Liquidation Breach**: `CRYPTO` position below `required_margin_cents` -> `LIQUIDATE`, exact positive `shortfall_cents`.
6. **Floor Division & Boundary Equality**: `TREASURY` position with fractional cent truncation `(10_005 * 9_500) // 10_000 == 9_504` and `warning_buffer_bps=0` where `effective_collateral_cents == required_margin_cents == warn_threshold_cents` -> `HEALTHY`.
7. **Zero Loan & Empty Positions**: `evaluate((), 0)` -> all zero cents and `HEALTHY`.
