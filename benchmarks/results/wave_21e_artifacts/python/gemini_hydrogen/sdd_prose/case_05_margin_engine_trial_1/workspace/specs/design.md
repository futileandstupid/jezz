# design.md
# Design: Margin Engine

## 1. Architecture Overview

The **Margin Engine** is a deterministic, integer-exact collateral valuation and margin policy evaluation package targeting Python 3.14. It is organized into two cohesive production modules and one unit test module:

- **`src/margin_engine/contracts.py`**: Defines domain enums (`AssetClass`, `MarginStatus`), strict Pydantic data contracts (`CollateralPosition`, `MarginSnapshot`), and the immutable basis-point lookup table mapping each `AssetClass` to its collateral weight.
- **`src/margin_engine/evaluator.py`**: Defines `MarginPolicyEvaluator`, encapsulating policy thresholds (`maintenance_bps`, `warning_buffer_bps`) and executing exact integer-arithmetic margin evaluation over collateral positions and loan obligations.
- **`tests/test_margin_engine.py`**: Verifies all EARS requirements (`REQ-01` through `REQ-12`), schema constraints, integer floor truncation, boundary conditions, and error handling via `pytest`.

### Design Principles
- **Exact Integer Arithmetic**: All monetary values are represented in integer cents (`int`), and all weights/thresholds are represented in integer basis points (`bps`, where `10_000 bps = 100.00%`). No `float` values or floating-point division (`/`) are used anywhere in the calculation path.
- **Fail-Fast Validation**: Pydantic `ConfigDict(extra="forbid")` and `Field(ge=0)` enforce structural and non-negativity invariants at model construction time, while `MarginPolicyEvaluator` validates policy bounds and loan amounts with descriptive `ValueError` exceptions.
- **Lookup-Driven Dispatch**: Asset class weights are resolved via a dictionary/mapping lookup table rather than `if/elif` chains.

---

## 2. Module & File Layout

| File | Responsibility |
| --- | --- |
| `src/margin_engine/contracts.py` | `AssetClass`, `MarginStatus`, `CollateralPosition`, `MarginSnapshot`, and `ASSET_CLASS_WEIGHT_BPS` |
| `src/margin_engine/evaluator.py` | `MarginPolicyEvaluator` (`__init__`, `evaluate`) |
| `tests/test_margin_engine.py` | `pytest` unit tests covering normal, boundary, and error scenarios |

---

## 3. Detailed Component Design

### 3.1 `src/margin_engine/contracts.py`

#### Enums
```python
from enum import StrEnum
from types import MappingProxyType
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
```

#### Lookup Table (`REQ-03`)
Use a read-only mapping (`MappingProxyType[AssetClass, int]`) to prevent accidental runtime mutation:
```python
BPS_DENOMINATOR: int = 10_000

ASSET_CLASS_WEIGHT_BPS: MappingProxyType[AssetClass, int] = MappingProxyType({
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
})
```

#### Pydantic Data Contracts (`REQ-01`, `REQ-02`)
```python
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
- `extra="forbid"` ensures any unexpected JSON/keyword fields raise `pydantic.ValidationError`.
- `market_value_cents: int = Field(ge=0)` rejects negative valuations.
- `AssetClass` and `MarginStatus` inherit from `StrEnum` for clean string serialization and strict enum validation.

---

### 3.2 `src/margin_engine/evaluator.py`

#### Class Signature & State
```python
from margin_engine.contracts import (
    ASSET_CLASS_WEIGHT_BPS,
    BPS_DENOMINATOR,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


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

#### Initialization (`__init__`) & Bounds Validation (`REQ-04`, `REQ-05`)
1. Validate `maintenance_bps`: must satisfy `1 <= maintenance_bps <= 10_000` (and reject `bool` if desired or check integer bounds; specifically check `not (1 <= maintenance_bps <= 10_000)`). On failure, raise `ValueError(f"maintenance_bps must be between 1 and 10_000 inclusive, got {maintenance_bps}")`.
2. Validate `warning_buffer_bps`: must satisfy `0 <= warning_buffer_bps <= 10_000`. On failure, raise `ValueError(f"warning_buffer_bps must be between 0 and 10_000 inclusive, got {warning_buffer_bps}")`.
3. Store `self._maintenance_bps: int = maintenance_bps` and `self._warning_buffer_bps: int = warning_buffer_bps` (or public read-only attributes).

#### Evaluation Algorithm (`evaluate`) (`REQ-06` through `REQ-12`)
1. **Input Guard (`REQ-06`)**:
   - If `loan_cents < 0`, raise `ValueError(f"loan_cents must be non-negative, got {loan_cents}")`.
2. **Effective Collateral Calculation (`REQ-07`)**:
   - For each `position` in `positions`, look up `bps = ASSET_CLASS_WEIGHT_BPS[position.asset_class]`.
   - Compute each position's individual contribution using integer floor division before summing:
     ```python
     effective_collateral_cents = sum(
         (p.market_value_cents * ASSET_CLASS_WEIGHT_BPS[p.asset_class]) // BPS_DENOMINATOR
         for p in positions
     )
     ```
   - Note: Per-position floor division before summing guarantees deterministic truncation semantics for odd cent values.
3. **Margin Thresholds Calculation (`REQ-08`)**:
   - `required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR`
   - `warning_threshold_cents = (loan_cents * (self._maintenance_bps + self._warning_buffer_bps)) // BPS_DENOMINATOR`
4. **Shortfall Calculation (`REQ-09`)**:
   - `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`
5. **Status Classification (`REQ-10`, `REQ-11`, `REQ-12`)**:
   - If `effective_collateral_cents < required_margin_cents`: `status = MarginStatus.LIQUIDATE`
   - Else if `effective_collateral_cents < warning_threshold_cents`: `status = MarginStatus.WARNING`
   - Else: `status = MarginStatus.HEALTHY`
   - Note: When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`. If `effective_collateral_cents == required_margin_cents`, the first two branches are false, yielding `MarginStatus.HEALTHY` (`REQ-12`).
6. **Return Snapshot**:
   - Construct and return `MarginSnapshot(effective_collateral_cents=effective_collateral_cents, required_margin_cents=required_margin_cents, shortfall_cents=shortfall_cents, status=status)`.

---

## 4. Error Handling & Boundary Matrix

| Condition | Trigger | Exception / Behavior |
| --- | --- | --- |
| `CollateralPosition` with `market_value_cents < 0` | `Field(ge=0)` | `pydantic.ValidationError` |
| `CollateralPosition` or `MarginSnapshot` with extra fields | `ConfigDict(extra="forbid")` | `pydantic.ValidationError` |
| `maintenance_bps < 1` or `maintenance_bps > 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` with descriptive message |
| `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` with descriptive message |
| `loan_cents < 0` | `MarginPolicyEvaluator.evaluate` | `ValueError` with descriptive message |
| `positions == ()` and `loan_cents == 0` | `MarginPolicyEvaluator.evaluate` | `MarginSnapshot(0, 0, 0, MarginStatus.HEALTHY)` |

---

## 5. Verification & Test Plan (`tests/test_margin_engine.py`)

Unit tests in `tests/test_margin_engine.py` will verify all requirements and acceptance scenarios:
1. **Contract Validation (`REQ-01`, `REQ-02`)**:
   - Reject negative `market_value_cents` (`-1`).
   - Reject unexpected extra fields on both `CollateralPosition` and `MarginSnapshot`.
   - Accept zero `market_value_cents` (`0`) and valid enum values.
2. **Asset Class Weights (`REQ-03`)**:
   - Verify exact basis-point weights for `CASH` (`10_000`), `TREASURY` (`9_500`), `CORP_BOND` (`8_000`), `EQUITY` (`7_000`), and `CRYPTO` (`4_000`).
3. **Policy & Loan Bounds (`REQ-04`, `REQ-05`, `REQ-06`)**:
   - `maintenance_bps` at `0`, `-1`, `10_001` raises `ValueError`; boundary values `1` and `10_000` succeed.
   - `warning_buffer_bps` at `-1`, `10_001` raises `ValueError`; boundary values `0` and `10_000` succeed.
   - `loan_cents = -1` raises `ValueError`.
4. **Status Classification & Exact Arithmetic (`REQ-07`..`REQ-12`)**:
   - Healthy portfolio (`eff >= warn`).
   - Warning portfolio (`req <= eff < warn`).
   - Liquidation portfolio (`eff < req`) with positive `shortfall_cents`.
   - Boundary equality (`eff == req` with `warning_buffer_bps == 0` -> `HEALTHY`, `shortfall_cents == 0`).
   - Mixed asset classes with odd cent values verifying per-position floor division (`// 10_000`) before summation.
   - Empty positions `()` with `loan_cents = 0` returning `0, 0, 0, MarginStatus.HEALTHY`.
