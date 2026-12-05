# Design Document: Margin Policy Engine (`margin_engine`)

## 1. Architectural Overview

The `margin_engine` package implements a deterministic, pure-integer collateral margin evaluation engine targeting **Python 3.14**. The architecture separates immutable data contracts and static risk weights from policy evaluation logic so each module maintains a single cohesive responsibility:

- **`src/margin_engine/contracts.py`**: Defines strongly typed domain enumerations (`AssetClass`, `MarginStatus`), Pydantic v2 data models (`CollateralPosition`, `MarginSnapshot`) with strict extra-field rejection, and the immutable asset-class collateral weight lookup table (`ASSET_CLASS_WEIGHT_BPS`).
- **`src/margin_engine/evaluator.py`**: Defines `MarginPolicyEvaluator`, which validates policy thresholds at construction time and performs exact integer-cent margin evaluation in a single linear pass over input positions.
- **`src/margin_engine/__init__.py`**: Package initializer exposing the public API surface while preserving direct submodule imports.
- **`tests/test_margin_engine.py`**: Comprehensive `pytest` suite verifying every requirement (`REQ-01` through `REQ-17`), boundary condition, integer truncation rule, and validation guardrail.

### Module Dependency Graph

```text
tests/test_margin_engine.py
  ├── margin_engine.contracts
  └── margin_engine.evaluator ──▶ margin_engine.contracts
```

`contracts.py` has no internal package dependencies (only Python standard library `enum`, `types`, `typing`, and `pydantic`). `evaluator.py` depends strictly on `contracts.py`.

---

## 2. Public Module, Type, and Function Definitions

### 2.1 `src/margin_engine/contracts.py`

```python
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

BPS_SCALE: Final[int] = 10_000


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

#### Design Notes (`contracts.py`)
- **`StrEnum` (`REQ-01`, `REQ-02`)**: Serializes directly to lowercase string values while maintaining enum type safety and exhaustive dictionary keying.
- **Immutable Lookup Table (`REQ-11`)**: `ASSET_CLASS_WEIGHT_BPS` uses `MappingProxyType` over a `dict[AssetClass, int]` to prevent accidental runtime mutation while providing $O(1)$ lookup without `if/elif` chains.
- **Strict Payload Validation (`REQ-03`–`REQ-06`)**: `ConfigDict(extra="forbid")` ensures unexpected fields raise `pydantic.ValidationError`. `Field(ge=0)` on `CollateralPosition.market_value_cents` rejects negative collateral values.

### 2.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    ASSET_CLASS_WEIGHT_BPS,
    BPS_SCALE,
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
    """Validate that value is a true int (excluding bool) within inclusive bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if value < min_value or (max_value is not None and value > max_value):
        if max_value is None:
            raise ValueError(f"{name} must be >= {min_value}, got {value}")
        raise ValueError(
            f"{name} must be between {min_value} and {max_value} inclusive, got {value}"
        )
    return value


class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        self._maintenance_bps: int = _validate_int_range(
            maintenance_bps,
            name="maintenance_bps",
            min_value=1,
            max_value=BPS_SCALE,
        )
        self._warning_buffer_bps: int = _validate_int_range(
            warning_buffer_bps,
            name="warning_buffer_bps",
            min_value=0,
            max_value=BPS_SCALE,
        )

    @property
    def maintenance_bps(self) -> int:
        return self._maintenance_bps

    @property
    def warning_buffer_bps(self) -> int:
        return self._warning_buffer_bps

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        ...
```

#### Design Notes (`evaluator.py`)
- **Boolean Exclusion (`REQ-07`, `REQ-08`, `REQ-10`)**: In Python, `bool` is a subclass of `int` (`isinstance(True, int)` is `True`). `_validate_int_range` explicitly checks `isinstance(value, bool) or not isinstance(value, int)` so `True`/`False`, `float`, `str`, and `None` are all rejected with descriptive `ValueError` exceptions.
- **Focused Cohesion**: `MarginPolicyEvaluator` encapsulates only policy configuration (`maintenance_bps`, `warning_buffer_bps`) and margin evaluation (`evaluate`). Read-only properties expose validated thresholds without permitting post-construction mutation that could violate invariants.

### 2.3 `src/margin_engine/__init__.py`

Re-exports the public symbols (`AssetClass`, `MarginStatus`, `ASSET_CLASS_WEIGHT_BPS`, `CollateralPosition`, `MarginSnapshot`, `MarginPolicyEvaluator`) via `__all__` for package-level imports.

---

## 3. Algorithms & Arithmetic Specification

All monetary computations use Python's arbitrary-precision `int` with floor division (`// 10_000`). No `float` literals, divisions (`/`), or conversions are permitted anywhere in the calculation path.

### 3.1 `MarginPolicyEvaluator.evaluate(positions, loan_cents)`

Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Input Guardrail (`REQ-10`)**:
   Validate `loan_cents` using `_validate_int_range(loan_cents, name="loan_cents", min_value=0)`.

2. **Per-Position Effective Collateral (`REQ-11`, `REQ-12`, `REQ-17`)**:
   Compute the effective collateral in a single $O(N)$ pass over `positions`, truncating **per position** before summing:
   ```python
   effective_collateral_cents = sum(
       (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class]) // BPS_SCALE
       for position in positions
   )
   ```
   - When `positions == ()`, `sum(...)` evaluates to `0` (`REQ-17`).
   - Per-position floor division guarantees conservative haircut rounding and prevents fractional-cent aggregation across positions.

3. **Margin Thresholds & Shortfall (`REQ-13`)**:
   ```python
   required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_SCALE
   warning_threshold_cents = (
       loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
   ) // BPS_SCALE
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```
   - Note: `maintenance_bps + warning_buffer_bps` can reach up to `20_000` (e.g., `10_000 + 10_000`); Python arbitrary-precision integers handle this without overflow.
   - `shortfall_cents` is always non-negative and reflects only the deficit below `required_margin_cents` (it is `0` for both `WARNING` and `HEALTHY`).

4. **Status Classification (`REQ-14`, `REQ-15`, `REQ-16`)**:
   ```python
   if effective_collateral_cents < required_margin_cents:
       status = MarginStatus.LIQUIDATE
   elif effective_collateral_cents < warning_threshold_cents:
       status = MarginStatus.WARNING
   else:
       status = MarginStatus.HEALTHY
   ```
   - Since `warning_buffer_bps >= 0`, `warning_threshold_cents >= required_margin_cents` always holds.
   - When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, so the `elif` branch is unreachable and accounts transition directly between `LIQUIDATE` and `HEALTHY`.
   - Boundary equalities:
     - `effective_collateral_cents == required_margin_cents < warning_threshold_cents` $\rightarrow$ `WARNING` (`shortfall_cents == 0`).
     - `effective_collateral_cents == warning_threshold_cents` $\rightarrow$ `HEALTHY` (`shortfall_cents == 0`).
     - `loan_cents == 0` and `positions == ()` $\rightarrow$ `effective == 0`, `required == 0`, `warning == 0`, `shortfall == 0`, `status == HEALTHY`.

5. **Snapshot Construction**:
   Return:
   ```python
   return MarginSnapshot(
       effective_collateral_cents=effective_collateral_cents,
       required_margin_cents=required_margin_cents,
       shortfall_cents=shortfall_cents,
       status=status,
   )
   ```

### 3.2 Complexity & Bounded Execution
- **Time Complexity**: $O(N)$ where $N = \text{len}(\text{positions})$.
- **Space Complexity**: $O(1)$ auxiliary space (generator expression over `positions`).
- **Termination**: Single bounded iteration over a finite `tuple`; no recursion or unbounded loops.

---

## 4. Error Handling & Validation Matrix

| Failure Condition | Component | Exception Type | Requirement |
| :--- | :--- | :--- | :--- |
| Extra/unexpected field on `CollateralPosition` or `MarginSnapshot` | `contracts.py` | `pydantic.ValidationError` | `REQ-05` |
| `CollateralPosition.market_value_cents < 0` | `contracts.py` | `pydantic.ValidationError` | `REQ-06` |
| Invalid `AssetClass` or `MarginStatus` value | `contracts.py` | `pydantic.ValidationError` | `REQ-01`, `REQ-02` |
| `maintenance_bps < 1` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | `REQ-07` |
| `maintenance_bps` is `bool` or non-`int` (e.g., `float`, `str`, `None`) | `MarginPolicyEvaluator.__init__` | `ValueError` | `REQ-07` |
| `warning_buffer_bps < 0` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | `REQ-08` |
| `warning_buffer_bps` is `bool` or non-`int` | `MarginPolicyEvaluator.__init__` | `ValueError` | `REQ-08` |
| `loan_cents < 0` | `MarginPolicyEvaluator.evaluate` | `ValueError` | `REQ-10` |
| `loan_cents` is `bool` or non-`int` | `MarginPolicyEvaluator.evaluate` | `ValueError` | `REQ-10` |

No exceptions are swallowed anywhere in the package. All `ValueError` messages include the offending parameter name, constraint, and received value or type.

---

## 5. Verification Strategy (`tests/test_margin_engine.py`)

Unit tests will be organized by requirement area using `pytest`:

1. **Contract & Schema Tests (`REQ-01`–`REQ-06`, `REQ-11`)**:
   - Verify enum members and exact string values for `AssetClass` and `MarginStatus`.
   - Verify `ASSET_CLASS_WEIGHT_BPS` covers every `AssetClass` member with exact basis-point weights (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`).
   - Verify `CollateralPosition` accepts `market_value_cents == 0` and rejects `< 0` (`ValidationError`).
   - Verify both `CollateralPosition` and `MarginSnapshot` reject unexpected extra fields (`ValidationError`).

2. **Evaluator Initialization Guardrail Tests (`REQ-07`–`REQ-09`)**:
   - Parametrized tests verifying `ValueError` for `maintenance_bps` in `{0, -1, 10_001, True, False, 5000.0, "5000", None}`.
   - Parametrized tests verifying `ValueError` for `warning_buffer_bps` in `{-1, 10_001, True, False, 500.0, "500", None}`.
   - Boundary acceptance tests for `maintenance_bps=1`, `maintenance_bps=10_000`, `warning_buffer_bps=0`, `warning_buffer_bps=10_000`, and omitted `warning_buffer_bps` defaulting to `0`.

3. **Evaluation & Exact Integer Arithmetic Tests (`REQ-10`–`REQ-17`)**:
   - Mixed asset class healthy portfolio (acceptance scenario 1).
   - Warning band strictly between `required_margin_cents` and `warning_threshold_cents`.
   - Boundary equality at `required_margin_cents` with positive `warning_buffer_bps` $\rightarrow$ `WARNING`.
   - Boundary equality at `warning_threshold_cents` $\rightarrow$ `HEALTHY`.
   - Default `warning_buffer_bps=0` at exact required margin $\rightarrow$ `HEALTHY` (skips `WARNING`).
   - Liquidation shortfall calculation when `effective_collateral_cents < required_margin_cents`.
   - Per-position floor division truncation test (`(101 * 9_500) // 10_000 == 95` per position, total `190` instead of `191`).
   - Empty positions with `loan_cents=0` (`HEALTHY`, all zeros) and `loan_cents > 0` (`LIQUIDATE` with full shortfall).
   - Invalid `loan_cents` (`-1`, `True`, `False`, `100.0`, `"100"`) raising `ValueError`.
