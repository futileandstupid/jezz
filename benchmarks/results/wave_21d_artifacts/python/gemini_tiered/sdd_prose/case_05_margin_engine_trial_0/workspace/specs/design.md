# Design Document: Margin Policy Evaluator (`margin_engine`)

## 1. Architecture Overview

The `margin_engine` package is structured as a minimal, two-module Python 3.14 library with strict separation between immutable domain contracts and policy evaluation logic:

```
src/
  margin_engine/
    __init__.py       # Package exports for public contracts and evaluator
    contracts.py      # Enums, immutable Pydantic v2 models, and basis-point weight lookup table
    evaluator.py      # MarginPolicyEvaluator with exact-integer valuation and status classification
tests/
  test_margin_engine.py  # Comprehensive pytest unit test suite
```

### Design Principles & Constitutional Alignment
- **Specification Primacy (Article I)**: All package paths, class/enum names, field names, defaults, and method signatures match `spec.md` verbatim.
- **Type Safety & Strict Modeling (Article II)**: Targets Python 3.14 with full type annotations, `enum.StrEnum` for discrete domain types, and frozen `pydantic.BaseModel` schemas with `extra="forbid"`.
- **Exact Integer Arithmetic (Article III)**: Every collateral weight, margin threshold, and shortfall calculation uses Python arbitrary-precision `int` and floor division (`// 10_000`). Floating-point (`float`) types and operations are strictly absent.
- **Input Containment & Fault Handling (Articles IV & V)**: Unexpected fields and negative market values are rejected at model construction via Pydantic `ValidationError`. Out-of-range basis-point parameters, negative loan balances, and `bool` values passed for integer parameters raise descriptive `ValueError` exceptions.
- **Cohesion & Lookup-Driven Control Flow (Article VI)**: `MarginPolicyEvaluator` owns only policy configuration and evaluation. Asset-class haircut weights are resolved through an immutable `MappingProxyType[AssetClass, int]` lookup table rather than `if/elif` branching.

---

## 2. Module Specifications & Public Definitions

### 2.1 `src/margin_engine/contracts.py`

Defines the immutable data contracts and canonical basis-point lookup constants.

```python
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

BPS_DENOMINATOR: Final[int] = 10_000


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


ASSET_CLASS_WEIGHT_BPS: Final[Mapping[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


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

#### Key Contract Guarantees
- `extra="forbid"` ensures any unknown keyword arguments raise `pydantic.ValidationError`.
- `frozen=True` guarantees immutability after construction, making `CollateralPosition` and `MarginSnapshot` safe to share across evaluations.
- `market_value_cents: int = Field(ge=0)` enforces non-negative integer valuation at the schema boundary.
- `ASSET_CLASS_WEIGHT_BPS` is wrapped in `MappingProxyType` to prevent accidental runtime mutation.

---

### 2.2 `src/margin_engine/evaluator.py`

Implements `MarginPolicyEvaluator` and internal integer-bounds validation helpers.

```python
from margin_engine.contracts import (
    ASSET_CLASS_WEIGHT_BPS,
    BPS_DENOMINATOR,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


def _validate_int_range(
    value: int,
    *,
    name: str,
    min_value: int,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {value}")
    return value


class MarginPolicyEvaluator:
    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None:
        self._maintenance_bps: int = _validate_int_range(
            maintenance_bps,
            name="maintenance_bps",
            min_value=1,
            max_value=BPS_DENOMINATOR,
        )
        self._warning_buffer_bps: int = _validate_int_range(
            warning_buffer_bps,
            name="warning_buffer_bps",
            min_value=0,
            max_value=BPS_DENOMINATOR,
        )

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        ...
```

### 2.3 `src/margin_engine/__init__.py`

Re-exports the public API (`AssetClass`, `MarginStatus`, `CollateralPosition`, `MarginSnapshot`, `MarginPolicyEvaluator`) via `__all__` for convenient top-level imports while keeping canonical module paths intact.

---

## 3. Core Algorithms & Data Flow

### 3.1 Evaluation Pipeline (`MarginPolicyEvaluator.evaluate`)

1. **Loan Validation**:
   - Validate `loan_cents` via `_validate_int_range(loan_cents, name="loan_cents", min_value=0)`. Rejects booleans (`isinstance(loan_cents, bool)`), non-integers, and negative values with `ValueError`.

2. **Per-Position Haircut Valuation (Exact Integer Floor Division)**:
   - Iterate once over `positions` (a finite `tuple[CollateralPosition, ...]`), resolving each position's basis-point weight via O(1) dictionary lookup:
     ```python
     effective_collateral_cents = sum(
         (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class])
         // BPS_DENOMINATOR
         for position in positions
     )
     ```
   - Floor division is applied **per position** before summing, matching REQ-3.2 and preventing fractional cent accumulation across positions.
   - For an empty tuple `()`, `sum(...)` evaluates cleanly to `0`.

3. **Margin Threshold & Shortfall Computation**:
   - Compute exact integer thresholds using basis-point scaling:
     ```python
     required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
     warning_margin_cents = (
         loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
     ) // BPS_DENOMINATOR
     shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
     ```
   - Because `self._warning_buffer_bps >= 0` and `loan_cents >= 0`, the invariant `warning_margin_cents >= required_margin_cents >= 0` always holds.

4. **Status Classification**:
   - Classify portfolio health across the three mutually exclusive, exhaustive intervals:
     - `effective_collateral_cents < required_margin_cents` -> `MarginStatus.LIQUIDATE`
     - `required_margin_cents <= effective_collateral_cents < warning_margin_cents` -> `MarginStatus.WARNING`
     - `effective_collateral_cents >= warning_margin_cents` -> `MarginStatus.HEALTHY`
   - When `warning_buffer_bps == 0`, `warning_margin_cents == required_margin_cents`, so the `WARNING` interval is empty and any portfolio meeting `required_margin_cents` is immediately `HEALTHY`.

5. **Snapshot Construction**:
   - Return an immutable `MarginSnapshot` instance populated with `effective_collateral_cents`, `required_margin_cents`, `shortfall_cents`, and `status`.

### 3.2 Complexity & Bounded Execution
- **Time Complexity**: $O(N)$ where $N = \text{len}(\text{positions})$.
- **Space Complexity**: $O(1)$ auxiliary memory (streaming generator expression into `sum`).
- **Termination**: Single bounded pass over an immutable tuple; no recursion or unbounded loops.

---

## 4. Error Handling Matrix

| Failure Condition | Trigger Location | Exception Type | Behavior |
| :--- | :--- | :--- | :--- |
| `maintenance_bps < 1` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid bounds `[1, 10_000]` and actual value. |
| `maintenance_bps` is `bool` or non-`int` | `MarginPolicyEvaluator.__init__` | `ValueError` | Explicitly rejects `bool` (despite `issubclass(bool, int)`) with type name. |
| `warning_buffer_bps < 0` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid bounds `[0, 10_000]` and actual value. |
| `warning_buffer_bps` is `bool` or non-`int` | `MarginPolicyEvaluator.__init__` | `ValueError` | Explicitly rejects `bool` and non-integers. |
| `loan_cents < 0` or `bool` / non-`int` | `MarginPolicyEvaluator.evaluate` | `ValueError` | Descriptive message before any calculation runs. |
| `CollateralPosition.market_value_cents < 0` | `CollateralPosition(...)` | `pydantic.ValidationError` | Rejected by `Field(ge=0)`. |
| Unknown extra field on `CollateralPosition` or `MarginSnapshot` | Model instantiation | `pydantic.ValidationError` | Rejected by `ConfigDict(extra="forbid")`. |
| Invalid `AssetClass` or `MarginStatus` value | Model instantiation | `pydantic.ValidationError` | Rejected by `StrEnum` validation. |
| Mutation attempt on `CollateralPosition` or `MarginSnapshot` | Attribute assignment | `pydantic.ValidationError` | Rejected by `ConfigDict(frozen=True)`. |

No exceptions are swallowed anywhere in the package.

---

## 5. Verification Strategy (`tests/test_margin_engine.py`)

Unit tests using `pytest` will verify:
1. **All Asset-Class Weights**: Multi-asset portfolio exercising `CASH` (`10_000`), `TREASURY` (`9_500`), `CORP_BOND` (`8_000`), `EQUITY` (`7_000`), and `CRYPTO` (`4_000`).
2. **Status Classification Boundaries**:
   - `HEALTHY` strictly above and exactly at `warning_margin_cents`.
   - `WARNING` strictly between thresholds and exactly at `required_margin_cents` when `warning_buffer_bps > 0`.
   - `LIQUIDATE` strictly below `required_margin_cents` with exact `shortfall_cents`.
   - Zero `warning_buffer_bps` (default and explicit `0`) collapsing the `WARNING` band.
3. **Integer Floor Truncation & Edge Cases**:
   - Per-position floor truncation (e.g., two `TREASURY` positions of `1` cent each yielding `0`).
   - Large integer cent values (verifying no float precision loss).
   - Empty `positions=()` with `loan_cents=0` (`HEALTHY`) and `loan_cents > 0` (`LIQUIDATE`).
4. **Validation & Error Paths**:
   - `MarginPolicyEvaluator` rejecting `maintenance_bps` in `{0, -1, 10_001, True, False}` and `warning_buffer_bps` in `{-1, 10_001, True, False}` with `ValueError`.
   - `evaluate` rejecting `loan_cents` in `{-1, -100, True, False}` with `ValueError`.
   - `CollateralPosition` and `MarginSnapshot` rejecting negative `market_value_cents`, unexpected extra fields, and post-init mutation with `ValidationError`.
