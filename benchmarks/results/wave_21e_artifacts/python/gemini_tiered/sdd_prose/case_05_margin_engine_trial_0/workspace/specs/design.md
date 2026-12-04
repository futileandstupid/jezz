# Design Document: Margin Policy Engine (`margin_engine`)

## 1. Architecture & Module Layout

The `margin_engine` package is structured around a clean separation between immutable-schema data contracts and stateless-evaluation policy logic, targeting **Python 3.14** with full explicit type annotations and exact integer arithmetic.

```
src/
  margin_engine/
    __init__.py        # Package exports (optional convenience re-exports)
    contracts.py       # StrEnum & Pydantic v2 BaseModel data contracts
    evaluator.py       # Lookup table & MarginPolicyEvaluator engine
tests/
  test_margin_engine.py  # Comprehensive pytest unit & acceptance test suite
```

### Dependency Direction
- `margin_engine.contracts` depends only on the Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`, `Field`). It has zero internal dependencies.
- `margin_engine.evaluator` imports contracts from `margin_engine.contracts` and standard library typing utilities (`typing.Final`, `types.MappingProxyType`).
- No floating-point types (`float`), external I/O, or mutable global state exist anywhere in the package.

---

## 2. Exact Public API & Data Contracts

### 2.1 `src/margin_engine/contracts.py`

All structured models enforce `ConfigDict(extra="forbid")` to reject unexpected fields (Article IV, REQ-04, REQ-06).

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

#### Contract Notes
- `AssetClass` and `MarginStatus` inherit from `enum.StrEnum`, guaranteeing JSON-friendly string serialization and exact string equality.
- `CollateralPosition.market_value_cents` uses `Field(ge=0)` so negative values fail immediately with `pydantic.ValidationError` (a subclass of `ValueError`).
- `MarginSnapshot` carries exact integer cent fields (`effective_collateral_cents`, `required_margin_cents`, `shortfall_cents`) and a `MarginStatus` classification.

---

### 2.2 `src/margin_engine/evaluator.py`

#### Module Constants & Weight Lookup Table

To satisfy Article VI (lookup tables over `if/elif` chains) and prevent accidental mutation, the asset-class haircut schedule is stored in a read-only `MappingProxyType`:

```python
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
MAX_BPS: Final[int] = 10_000
MIN_WARNING_BUFFER_BPS: Final[int] = 0

ASSET_CLASS_WEIGHT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)
```

#### `MarginPolicyEvaluator` Public Interface

```python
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

#### Cohesion & Internal State
- `MarginPolicyEvaluator` has a single cohesive responsibility: validating and holding policy parameters (`_maintenance_bps`, `_warning_buffer_bps`) and evaluating collateral portfolios against that policy.
- No unrelated stateless helper methods are attached to the class; validation helper functions (e.g., `_validate_int_in_range` / `_validate_non_negative_int`) live as private module-level functions if factored out.

---

## 3. Algorithms & Exact Integer Arithmetic

All monetary and basis-point computations use Python arbitrary-precision `int` and floor division (`//`) with denominator `10_000` (`BPS_DENOMINATOR`). `float` is never used (Article III).

### 3.1 Effective Collateral Calculation (REQ-11, REQ-12)

For each `position` in `positions`:
1. Look up `weight_bps = ASSET_CLASS_WEIGHT_BPS[position.asset_class]`.
2. Compute the position's integer contribution with floor truncation **per position**:
   ```python
   contribution_cents = (position.market_value_cents * weight_bps) // BPS_DENOMINATOR
   ```
3. Sum all per-position contributions:
   ```python
   effective_collateral_cents = sum(
       (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class])
       // BPS_DENOMINATOR
       for position in positions
   )
   ```
- **Empty portfolio**: `sum(...)` over an empty tuple yields `0` (REQ-12).
- **Truncation semantics**: Performing `// 10_000` per position rather than after summing ensures conservative, deterministic per-position haircut accounting (e.g., two `TREASURY` positions of `1` cent each contribute `0 + 0 = 0`, not `1`).
- **Complexity**: $O(N)$ time, $O(1)$ auxiliary space for $N = \text{len}(\text{positions})$.

### 3.2 Threshold & Shortfall Calculations (REQ-13, REQ-14)

```python
required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
warning_threshold_cents = (
    loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
) // BPS_DENOMINATOR
shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
```

- Because `maintenance_bps >= 1`, `warning_buffer_bps >= 0`, and `loan_cents >= 0`, the invariant `0 <= required_margin_cents <= warning_threshold_cents` always holds.
- When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, collapsing the `WARNING` interval `[required_margin_cents, warning_threshold_cents)` to empty.
- When `loan_cents == 0`, both thresholds are `0`, `shortfall_cents == 0`, and any `effective_collateral_cents >= 0` evaluates to `MarginStatus.HEALTHY`.

### 3.3 Status Classification (REQ-15, REQ-16, REQ-17)

Evaluate status in strict ascending threshold order:

```python
if effective_collateral_cents < required_margin_cents:
    status = MarginStatus.LIQUIDATE
elif effective_collateral_cents < warning_threshold_cents:
    status = MarginStatus.WARNING
else:
    status = MarginStatus.HEALTHY
```

| Condition | Returned `MarginStatus` | `shortfall_cents` |
| --- | --- | --- |
| `eff < req` | `MarginStatus.LIQUIDATE` | `req - eff` (`> 0`) |
| `req <= eff < warn` | `MarginStatus.WARNING` | `0` |
| `eff >= warn` | `MarginStatus.HEALTHY` | `0` |

Note that `eff == req` yields `WARNING` when `req < warn` (`warning_buffer_bps > 0` and sufficient `loan_cents`), and `HEALTHY` when `req == warn`.

---

## 4. Input Validation & Error-Handling Design

All invalid inputs raise descriptive `ValueError` (or `pydantic.ValidationError`, which subclasses `ValueError`). Exceptions are never swallowed (Article V).

### 4.1 Strict Integer Validation Helper

In Python, `isinstance(True, int)` is `True` because `bool` subclasses `int`. To satisfy REQ-07, REQ-08, and REQ-10, integer parameters must explicitly reject `bool`:

```python
def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
```

### 4.2 Validation Rules Matrix

| Entry Point | Parameter | Valid Domain | Failure Behavior |
| --- | --- | --- | --- |
| `CollateralPosition(...)` | `market_value_cents` | `int >= 0` | Pydantic `ValidationError` (`ValueError`) |
| `CollateralPosition(...)` | extra kwargs | forbidden (`extra="forbid"`) | Pydantic `ValidationError` (`ValueError`) |
| `MarginSnapshot(...)` | extra kwargs | forbidden (`extra="forbid"`) | Pydantic `ValidationError` (`ValueError`) |
| `MarginPolicyEvaluator.__init__` | `maintenance_bps` | strict `int` in `[1, 10_000]` | `ValueError("maintenance_bps must be an integer between 1 and 10_000")` |
| `MarginPolicyEvaluator.__init__` | `warning_buffer_bps` | strict `int` in `[0, 10_000]` | `ValueError("warning_buffer_bps must be an integer between 0 and 10_000")` |
| `MarginPolicyEvaluator.evaluate` | `loan_cents` | strict `int >= 0` | `ValueError("loan_cents must be a non-negative integer")` |
| `MarginPolicyEvaluator.evaluate` | `position.asset_class` | member of `ASSET_CLASS_WEIGHT_BPS` | `ValueError(f"Unsupported asset class: {position.asset_class!r}")` (defensive check if lookup fails) |

### 4.3 Boundary Conditions Checked
- `maintenance_bps`: `0`, `-1`, `10_001`, `True`, `False`, `5000.0` -> `ValueError`; `1` and `10_000` -> valid.
- `warning_buffer_bps`: `-1`, `10_001`, `True`, `False`, `0.0` -> `ValueError`; `0` and `10_000` -> valid.
- `loan_cents`: `-1`, `True`, `False`, `100.0` -> `ValueError`; `0` and large integers (e.g., `10**18`) -> valid without overflow or precision loss.

---

## 5. Governance Compliance Summary

- **Article I (Specification Primacy)**: Exact paths (`src/margin_engine/contracts.py`, `src/margin_engine/evaluator.py`, `tests/test_margin_engine.py`), exact class/enum/field names, and exact method signatures preserved verbatim.
- **Article II (Type Safety & Data Modeling)**: Python 3.14 annotations throughout; `StrEnum` for `AssetClass`/`MarginStatus`; `pydantic.BaseModel` with `ConfigDict(extra="forbid")` for `CollateralPosition`/`MarginSnapshot`.
- **Article III (Exact Financial & Integer Arithmetic)**: Pure `int` arithmetic with `// 10_000`; zero `float` usage.
- **Article IV (Security & Input Containment)**: Unexpected fields rejected via `extra="forbid"`; strict integer type and range validation.
- **Article V (Fault Handling & Bounded Execution)**: Explicit `ValueError` on all invalid inputs; linear single-pass summation over finite `positions` tuple.
- **Article VI (Cohesion & Clean Control Flow)**: `ASSET_CLASS_WEIGHT_BPS` lookup table instead of `if/elif` chains; single-responsibility `MarginPolicyEvaluator`.
- **Article VII (Verification)**: Full `pytest` suite covering all 17 EARS requirements and acceptance scenarios.

---

## 6. Verification & Test Plan (`tests/test_margin_engine.py`)

The test suite will verify every requirement and acceptance scenario:

1. **Contract Tests (REQ-01..REQ-06)**:
   - Enum member names and string values for `AssetClass` and `MarginStatus`.
   - Valid construction of `CollateralPosition` (including `market_value_cents=0`) and `MarginSnapshot`.
   - `ValidationError` / `ValueError` on `market_value_cents < 0`, invalid `asset_class`, and unexpected extra fields on both models.
2. **Policy Initialization Validation (REQ-07..REQ-09)**:
   - Default `warning_buffer_bps == 0` when omitted.
   - Inclusive boundaries `maintenance_bps in {1, 10_000}` and `warning_buffer_bps in {0, 10_000}` succeed.
   - Out-of-range (`0`, `-1`, `10_001`) and non-strict-int (`True`, `False`, `5000.0`, `"5000"`) raise `ValueError`.
3. **Evaluation Scenarios (REQ-10..REQ-17)**:
   - Mixed 5-asset-class portfolio -> `HEALTHY` (`eff=38_500`, `req=25_000`, `shortfall=0`).
   - Single `EQUITY` position in warning band -> `WARNING` (`eff=28_000`, `req=25_000`, `shortfall=0`).
   - Single `CRYPTO` position below maintenance -> `LIQUIDATE` (`eff=20_000`, `req=25_000`, `shortfall=5_000`).
   - Exact boundary equality: `eff == req < warn` (`WARNING`), `eff == warn` (`HEALTHY`), `eff == req - 1` (`LIQUIDATE`, `shortfall=1`).
   - Default `warning_buffer_bps=0` eliminating `WARNING` band.
   - Per-position integer floor truncation (`2 x TREASURY @ 1 cent` -> `eff=0`, not `1`).
   - Empty positions and `loan_cents=0` -> `HEALTHY`, all zero cent values.
   - Empty positions with positive `loan_cents` -> `LIQUIDATE`, `shortfall == required_margin_cents`.
   - Invalid `loan_cents` (`-1`, `True`, `False`, `100.0`) -> `ValueError`.
   - Large monetary values (e.g., `10**18` cents) verifying exact integer arithmetic without float precision drift.
