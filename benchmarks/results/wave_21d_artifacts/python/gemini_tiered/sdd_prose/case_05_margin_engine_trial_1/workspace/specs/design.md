# Design Document: Margin Policy Evaluation Engine (`margin_engine`)

## 1. Architecture Overview

The `margin_engine` package implements a deterministic, integer-exact collateralized loan margin evaluation engine targeting Python 3.14. It separates immutable domain data contracts from policy evaluation logic across two cohesive modules:

```text
src/margin_engine/
├── __init__.py       # Package re-exports (optional convenience)
├── contracts.py      # StrEnum definitions and strict Pydantic v2 data models
└── evaluator.py      # Advance-rate lookup table and MarginPolicyEvaluator

tests/
└── test_margin_engine.py  # Comprehensive pytest suite covering REQ-01..REQ-18
```

### Dependency Direction

```text
tests/test_margin_engine.py
        │
        ├──► margin_engine.contracts  (pydantic, enum.StrEnum)
        └──► margin_engine.evaluator  ──► margin_engine.contracts
```

- `contracts.py` has no internal project dependencies; it depends only on the Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`, `Field`).
- `evaluator.py` depends on `contracts.py` and the Python standard library (`collections.abc.Mapping`, `types.MappingProxyType`, `typing.Final`).
- Neither module performs I/O, network access, or floating-point arithmetic.

---

## 2. Public Types, Enums, and Function Signatures

### 2.1 `src/margin_engine/contracts.py`

All domain models enforce strict schema containment via `ConfigDict(extra="forbid")` (REQ-04) so unexpected JSON keys or keyword arguments raise `pydantic.ValidationError`.

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps (100.00%)
    TREASURY = "treasury"    #  9_500 bps ( 95.00%)
    CORP_BOND = "corp_bond"  #  8_000 bps ( 80.00%)
    EQUITY = "equity"        #  7_000 bps ( 70.00%)
    CRYPTO = "crypto"        #  4_000 bps ( 40.00%)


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

#### Contract Invariants
- `AssetClass` (REQ-01) and `MarginStatus` (REQ-02) subclass `enum.StrEnum`, enabling seamless string serialization and validation via `model_validate`.
- `CollateralPosition.market_value_cents` (REQ-03, REQ-05) is constrained with `Field(ge=0)`, rejecting negative values with `ValidationError`.
- Both `CollateralPosition` and `MarginSnapshot` (REQ-04, REQ-06) reject extra fields via `model_config = ConfigDict(extra="forbid")`.

### 2.2 `src/margin_engine/evaluator.py`

```python
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: Final[int] = 10_000
MIN_MAINTENANCE_BPS: Final[int] = 1
MIN_WARNING_BUFFER_BPS: Final[int] = 0
MAX_BPS: Final[int] = 10_000

ASSET_CLASS_ADVANCE_RATES_BPS: Final[Mapping[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)


class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

#### Design Notes
- **Immutable Lookup Table (REQ-09, Article VI)**: `ASSET_CLASS_ADVANCE_RATES_BPS` is wrapped in `MappingProxyType` to prevent accidental runtime mutation while providing O(1) lookup without `if/elif` chains.
- **Cohesive Class Responsibility (Article VI)**: `MarginPolicyEvaluator` encapsulates only the validated margin policy parameters (`_maintenance_bps`, `_warning_buffer_bps`) and the `evaluate` method (plus optional private helper `_validate_int_range` / `_classify_status` as needed).

---

## 3. Algorithms & Arithmetic Specification

All financial and basis-point calculations use Python arbitrary-precision `int` and integer floor division (`// 10_000`). Floating-point operations (`float`, true division `/`) are strictly prohibited (REQ-18, Article III).

### 3.1 Integer Validation Helper

Because `bool` is a subclass of `int` in Python (`isinstance(True, int) is True`), all integer parameter checks explicitly reject booleans:

```python
def _validate_int_in_range(
    value: int,
    *,
    name: str,
    min_value: int,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int, got {type(value).__name__}")
    if value < min_value or (max_value is not None and value > max_value):
        bound = f"[{min_value}, {max_value}]" if max_value is not None else f">= {min_value}"
        raise ValueError(f"{name} must be in {bound}, got {value}")
    return value
```

### 3.2 Policy Initialization (`MarginPolicyEvaluator.__init__`)

1. Validate `maintenance_bps` as a non-`bool` `int` within `[1, 10_000]` (REQ-07).
2. Validate `warning_buffer_bps` (default `0`) as a non-`bool` `int` within `[0, 10_000]` (REQ-08).
3. Store `self._maintenance_bps` and `self._warning_buffer_bps`.
4. **Important**: Do **not** reject `maintenance_bps + warning_buffer_bps > 10_000`. The spec explicitly permits combinations like `maintenance_bps=8_000, warning_buffer_bps=3_000` (yielding a `11_000` bps warning threshold).

### 3.3 Evaluation Pipeline (`MarginPolicyEvaluator.evaluate`)

Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Validate `loan_cents`** (REQ-10):
   - Reject `bool`, non-`int`, or `loan_cents < 0` with a descriptive `ValueError`.

2. **Compute Effective Collateral** (REQ-09, REQ-11):
   - For each position `p` in `positions`:
     - Look up `advance_bps = ASSET_CLASS_ADVANCE_RATES_BPS[p.asset_class]`.
     - Compute per-position effective value: `(p.market_value_cents * advance_bps) // BPS_DENOMINATOR`.
   - Sum per-position floored values:
     ```python
     effective_collateral_cents = sum(
         (p.market_value_cents * ASSET_CLASS_ADVANCE_RATES_BPS[p.asset_class]) // BPS_DENOMINATOR
         for p in positions
     )
     ```
   - Floor division is applied **per position before summing** so sub-cent remainders are conservatively truncated per position rather than aggregated.
   - When `positions` is empty (`()`), `effective_collateral_cents == 0`.

3. **Compute Required Margin & Warning Threshold** (REQ-12, REQ-13):
   ```python
   required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
   warning_threshold_cents = (
       loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
   ) // BPS_DENOMINATOR
   ```
   - Note: Since `warning_buffer_bps >= 0` and `loan_cents >= 0`, `warning_threshold_cents >= required_margin_cents` always holds.

4. **Compute Margin Shortfall** (REQ-14):
   ```python
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```
   - Strictly non-negative (`shortfall_cents >= 0`).
   - Equal to `0` whenever `status` is `WARNING` or `HEALTHY`.

5. **Classify Margin Status** (REQ-15, REQ-16, REQ-17):
   ```python
   if effective_collateral_cents < required_margin_cents:
       status = MarginStatus.LIQUIDATE
   elif effective_collateral_cents < warning_threshold_cents:
       status = MarginStatus.WARNING
   else:
       status = MarginStatus.HEALTHY
   ```
   - Boundary behavior:
     - `effective_collateral_cents < required_margin_cents` -> `LIQUIDATE` (strictly below required margin).
     - `required_margin_cents <= effective_collateral_cents < warning_threshold_cents` -> `WARNING` (inclusive of `required_margin_cents` when `warning_threshold_cents > required_margin_cents`).
     - `effective_collateral_cents >= warning_threshold_cents` -> `HEALTHY` (when `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, so equality resolves to `HEALTHY`).

6. **Construct and Return Snapshot** (REQ-06):
   ```python
   return MarginSnapshot(
       effective_collateral_cents=effective_collateral_cents,
       required_margin_cents=required_margin_cents,
       shortfall_cents=shortfall_cents,
       status=status,
   )
   ```

### 3.4 Complexity
- **Time Complexity**: $O(N)$ where $N = \text{len}(\text{positions})$ (single linear pass with $O(1)$ dictionary lookup per position).
- **Space Complexity**: $O(1)$ auxiliary memory.

---

## 4. Error Handling & Boundary Behavior

| Condition | Trigger Site | Exception Type | Behavior / Rationale |
|---|---|---|---|
| `maintenance_bps < 1` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating allowed range `[1, 10000]` and invalid value (REQ-07). |
| `maintenance_bps` is `bool` or non-`int` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message rejecting non-integer / boolean inputs (REQ-07). |
| `warning_buffer_bps < 0` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating allowed range `[0, 10000]` and invalid value (REQ-08). |
| `warning_buffer_bps` is `bool` or non-`int` | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message rejecting non-integer / boolean inputs (REQ-08). |
| `loan_cents < 0` | `MarginPolicyEvaluator.evaluate` | `ValueError` | Descriptive message stating `loan_cents` must be `>= 0` (REQ-10). |
| `loan_cents` is `bool` or non-`int` | `MarginPolicyEvaluator.evaluate` | `ValueError` | Descriptive message rejecting non-integer / boolean inputs (REQ-10). |
| Unknown `AssetClass` (defensive guard) | `MarginPolicyEvaluator.evaluate` | `ValueError` | Raises descriptive `ValueError` if an unmapped asset class is ever passed. |
| `CollateralPosition.market_value_cents < 0` | `CollateralPosition` init / `model_validate` | `pydantic.ValidationError` | Enforced by `Field(ge=0)` (REQ-05). Note: `ValidationError` subclasses `ValueError`. |
| Invalid `asset_class` string/value | `CollateralPosition` init / `model_validate` | `pydantic.ValidationError` | Enforced by `AssetClass(StrEnum)` (REQ-01, REQ-03). |
| Extra/unexpected fields on models | `CollateralPosition` / `MarginSnapshot` | `pydantic.ValidationError` | Enforced by `ConfigDict(extra="forbid")` (REQ-04). |

No exceptions are swallowed anywhere in the package (Article V).

---

## 5. Verification & Test Plan (`tests/test_margin_engine.py`)

The `pytest` suite will verify all requirements and acceptance scenarios:

1. **Contract Validation (`REQ-01`..`REQ-06`)**:
   - Verify exact enum members and string values for `AssetClass` and `MarginStatus`.
   - Verify `CollateralPosition` accepts `market_value_cents == 0` and positive integers, and rejects negative values with `ValidationError`.
   - Verify `CollateralPosition` and `MarginSnapshot` reject extra/unexpected fields via both constructor and `model_validate`.
2. **Evaluator Configuration Validation (`REQ-07`, `REQ-08`)**:
   - Boundary acceptance: `maintenance_bps` at `1` and `10_000`; `warning_buffer_bps` at `0` and `10_000` (including combined sum `> 10_000`, e.g., `8_000 + 3_000`).
   - Rejection with `ValueError`: `maintenance_bps` in `{0, -1, 10_001, True, False}`, `warning_buffer_bps` in `{-1, 10_001, True, False}`.
3. **Evaluation Valuation & Classification (`REQ-09`..`REQ-18`)**:
   - All five asset classes combined (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) yielding `HEALTHY` with exact integer total `38_500`.
   - `WARNING` band with `shortfall_cents == 0`.
   - `LIQUIDATE` classification with positive `shortfall_cents`.
   - Exact boundaries:
     - `eff == req` with `warning_buffer_bps == 0` -> `HEALTHY`.
     - `eff == req` with `warning_buffer_bps > 0` -> `WARNING`.
     - `eff == warn` with `warning_buffer_bps > 0` -> `HEALTHY`.
     - `eff == req - 1` -> `LIQUIDATE`, `shortfall_cents == 1`.
   - Per-position integer floor truncation (two `TREASURY` positions of `1` cent each -> `0` effective collateral, not `1`).
   - Zero loan with empty positions `()` -> `0`, `0`, `0`, `HEALTHY`.
   - Invalid `loan_cents` (`-1`, `True`, `False`) raising `ValueError`.
   - Large integer precision test (e.g., values beyond 53-bit IEEE-754 float precision such as `10**18 + 3` cents) confirming exact integer arithmetic without float drift.
