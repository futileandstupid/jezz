# Design Document: Margin Policy Engine (`margin_engine`)

## 1. Architectural Overview

The `margin_engine` package implements a deterministic, exact-integer margin policy evaluation engine targeting **Python 3.14**. It separates validated domain contracts from policy evaluation logic across two focused modules, ensuring strict type safety, zero floating-point arithmetic, and fail-fast input validation.

### Package & File Layout

```
src/
  margin_engine/
    __init__.py          # Package exports for public contracts and evaluator
    contracts.py         # StrEnum types, Pydantic BaseModel schemas, and weight lookup table
    evaluator.py         # MarginPolicyEvaluator and exact-integer evaluation logic
tests/
  test_margin_engine.py  # Pytest unit and boundary test suite
```

### Module Dependency Graph

```
tests/test_margin_engine.py
  ├──> margin_engine.contracts
  └──> margin_engine.evaluator
         └──> margin_engine.contracts
```

- `contracts.py` has no internal dependencies (only `enum.StrEnum`, `typing.Final`, and `pydantic`).
- `evaluator.py` depends exclusively on `contracts.py`.
- `MarginPolicyEvaluator` maintains a single cohesive responsibility: holding validated policy thresholds and evaluating collateral portfolios against a loan balance.

---

## 2. Exact Public Types, Enums, Constants, and Signatures

### 2.1 Module: `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from typing import Final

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


BPS_DENOMINATOR: Final[int] = 10_000

COLLATERAL_WEIGHT_BPS: Final[dict[AssetClass, int]] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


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
- **`ConfigDict(extra="forbid")`**: Applied to both `CollateralPosition` and `MarginSnapshot` so any unexpected payload field raises `pydantic.ValidationError` (REQ-005).
- **`market_value_cents: int = Field(ge=0)`**: Rejects negative market values via Pydantic field constraints (REQ-003, REQ-005).
- **`COLLATERAL_WEIGHT_BPS`**: Explicit `dict[AssetClass, int]` lookup table mapping every `AssetClass` member to its basis-point collateral weight (REQ-010). Eliminates `if/elif` branching per Article VI.

---

### 2.2 Module: `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    BPS_DENOMINATOR,
    COLLATERAL_WEIGHT_BPS,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


class MarginPolicyEvaluator:
    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None: ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

#### Internal State
- `self._maintenance_bps: int` — validated integer in `[1, 10_000]`.
- `self._warning_buffer_bps: int` — validated integer in `[0, 10_000]` (defaults to `0`).

#### Module-Level Validation Helper
To keep `MarginPolicyEvaluator` focused on its core responsibility without attaching unrelated stateless utility methods (Article VI), integer-type and bounds checks are implemented in a private module-level helper:

```python
def _validate_int_bounds(
    value: int,
    *,
    name: str,
    min_value: int,
    max_value: int | None = None,
) -> int:
    ...
```

---

## 3. Algorithms & Exact Integer Arithmetic

All monetary and basis-point calculations strictly use Python arbitrary-precision integers (`int`) with floor division (`//`) and zero `float` operations (Article III, REQ-016).

### 3.1 Effective Collateral Calculation

For an input tuple `positions: tuple[CollateralPosition, ...]`: 

1. For each `position` in `positions`, look up `weight_bps = COLLATERAL_WEIGHT_BPS[position.asset_class]` in $O(1)$ time.
2. Compute each position's haircutted contribution using exact integer floor division:
   ```python
   (position.market_value_cents * weight_bps) // BPS_DENOMINATOR
   ```
3. Sum per-position truncated values:
   ```python
   effective_collateral_cents = sum(
       (position.market_value_cents * COLLATERAL_WEIGHT_BPS[position.asset_class])
       // BPS_DENOMINATOR
       for position in positions
   )
   ```

- **Per-Position Truncation Invariant**: Truncation is applied *per position* prior to summation, matching REQ-010 and the acceptance scenario where two `TREASURY` positions of `1` cent each yield `(1 * 9_500) // 10_000 == 0` each, totaling `0`.
- **Empty Portfolio Invariant**: When `positions == ()`, `sum(...)` evaluates to `0`.

### 3.2 Thresholds & Shortfall Calculation

Given validated `loan_cents >= 0`, `self._maintenance_bps`, and `self._warning_buffer_bps`:

```python
required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
warning_threshold_cents = (
    loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
) // BPS_DENOMINATOR
shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
```

- **Monotonicity Invariant**: Since `loan_cents >= 0` and `warning_buffer_bps >= 0`, `warning_threshold_cents >= required_margin_cents` always holds.
- **Combined Basis Points**: `self._maintenance_bps + self._warning_buffer_bps` lies in `[1, 20_000]`. Python's arbitrary-precision integers prevent overflow regardless of `loan_cents` magnitude.
- **Zero Warning Buffer**: When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, collapsing the `WARNING` band to empty.

### 3.3 Margin Status Classification

```python
if effective_collateral_cents < required_margin_cents:
    status = MarginStatus.LIQUIDATE
elif effective_collateral_cents < warning_threshold_cents:
    status = MarginStatus.WARNING
else:
    status = MarginStatus.HEALTHY
```

| Condition | Resulting `status` | `shortfall_cents` |
| --- | --- | --- |
| `effective_collateral_cents < required_margin_cents` | `MarginStatus.LIQUIDATE` | `required_margin_cents - effective_collateral_cents` (> 0) |
| `required_margin_cents <= effective_collateral_cents < warning_threshold_cents` | `MarginStatus.WARNING` | `0` |
| `effective_collateral_cents >= warning_threshold_cents` | `MarginStatus.HEALTHY` | `0` |

### 3.4 Complexity Analysis
- **Time Complexity**: $O(N)$ where $N = \text{len}(\text{positions})$, with $O(1)$ dictionary lookups per position.
- **Space Complexity**: $O(1)$ auxiliary space (generator expression over `positions`, single `MarginSnapshot` allocation).
- **Bounded Execution**: Single finite linear pass over `positions` with no recursion or unbounded loops (Article V).

---

## 4. Error Handling & Input Containment

All invalid inputs fail fast with explicit exceptions; no exceptions are swallowed.

| Entry Point | Invalid Condition | Exception | Message Guidance |
| --- | --- | --- | --- |
| `MarginPolicyEvaluator.__init__` | `isinstance(maintenance_bps, bool)` or `not isinstance(maintenance_bps, int)` | `ValueError` | `"maintenance_bps must be an integer, got <type>"` |
| `MarginPolicyEvaluator.__init__` | `maintenance_bps < 1` or `maintenance_bps > 10_000` | `ValueError` | `"maintenance_bps must be between 1 and 10000 inclusive, got <value>"` |
| `MarginPolicyEvaluator.__init__` | `isinstance(warning_buffer_bps, bool)` or `not isinstance(warning_buffer_bps, int)` | `ValueError` | `"warning_buffer_bps must be an integer, got <type>"` |
| `MarginPolicyEvaluator.__init__` | `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` | `ValueError` | `"warning_buffer_bps must be between 0 and 10000 inclusive, got <value>"` |
| `MarginPolicyEvaluator.evaluate` | `isinstance(loan_cents, bool)` or `not isinstance(loan_cents, int)` | `ValueError` | `"loan_cents must be an integer, got <type>"` |
| `MarginPolicyEvaluator.evaluate` | `loan_cents < 0` | `ValueError` | `"loan_cents must be >= 0, got <value>"` |
| `CollateralPosition(...)` | `market_value_cents < 0`, invalid `asset_class`, missing required fields, or extra unexpected fields | `pydantic.ValidationError` | Standard Pydantic v2 validation diagnostics |
| `MarginSnapshot(...)` | Missing/malformed fields, invalid `status`, or extra unexpected fields | `pydantic.ValidationError` | Standard Pydantic v2 validation diagnostics |

> **Python `bool` Subclass Guard**: Because `isinstance(True, int)` is `True` in Python, `_validate_int_bounds` explicitly checks `isinstance(value, bool) or not isinstance(value, int)` before checking numeric bounds (REQ-006, REQ-007, REQ-009).

---

## 5. Requirement Traceability Matrix

| Requirement | Implementation Location | Verification Coverage (`tests/test_margin_engine.py`) |
| --- | --- | --- |
| REQ-001 | `contracts.py::AssetClass` | Enum member values and count assertions |
| REQ-002 | `contracts.py::MarginStatus` | Enum member values and count assertions |
| REQ-003 | `contracts.py::CollateralPosition` | Valid construction, `market_value_cents == 0`, negative rejection |
| REQ-004 | `contracts.py::MarginSnapshot` | Valid construction and field type assertions |
| REQ-005 | `contracts.py::CollateralPosition`, `MarginSnapshot` | Extra fields, malformed types, and negative `market_value_cents` raise `ValidationError` |
| REQ-006 | `evaluator.py::MarginPolicyEvaluator.__init__` | `0`, `-1`, `10_001`, `True`, `False`, `5000.0`, `"5000"` raise `ValueError`; `1` and `10_000` succeed |
| REQ-007 | `evaluator.py::MarginPolicyEvaluator.__init__` | `-1`, `10_001`, `True`, `False`, `100.0`, `"100"` raise `ValueError`; `0` and `10_000` succeed |
| REQ-008 | `evaluator.py::MarginPolicyEvaluator.__init__` | Omitting `warning_buffer_bps` behaves identically to `warning_buffer_bps=0` |
| REQ-009 | `evaluator.py::MarginPolicyEvaluator.evaluate` | `loan_cents=-1`, `True`, `False`, `100.0`, `"100"` raise `ValueError` |
| REQ-010 | `contracts.py::COLLATERAL_WEIGHT_BPS`, `evaluator.py::evaluate` | All 5 asset classes, mixed portfolios, per-position floor truncation |
| REQ-011 | `evaluator.py::MarginPolicyEvaluator.evaluate` | Floor-truncated required and warning thresholds across exact and non-divisible loans |
| REQ-012 | `evaluator.py::MarginPolicyEvaluator.evaluate` | Positive shortfall on liquidation, `0` shortfall on warning/healthy |
| REQ-013 | `evaluator.py::MarginPolicyEvaluator.evaluate` | `effective_collateral_cents < required_margin_cents` -> `LIQUIDATE` |
| REQ-014 | `evaluator.py::MarginPolicyEvaluator.evaluate` | Exact `== required_margin_cents` and interior warning band -> `WARNING` |
| REQ-015 | `evaluator.py::MarginPolicyEvaluator.evaluate` | Exact `== warning_threshold_cents`, above threshold, zero-buffer boundary, empty/zero loan -> `HEALTHY` |
| REQ-016 | `contracts.py`, `evaluator.py` | Large-integer precision tests (> $2^{53}$ cents) and exact `int` return type checks |

---

## 6. Verification Strategy (`tests/test_margin_engine.py`)

The `pytest` suite will be organized into focused test groups:
1. **Contract Validation Tests**: Verify `AssetClass`, `MarginStatus`, `CollateralPosition`, `MarginSnapshot`, `COLLATERAL_WEIGHT_BPS`, and `ValidationError` on negative values, bad enums, and extra fields.
2. **Policy Initialization Tests**: Parametrized boundary tests for `maintenance_bps` (`1`, `10_000`, `0`, `-1`, `10_001`, `bool`, `float`, `str`) and `warning_buffer_bps` (`0`, `10_000`, `-1`, `10_001`, `bool`, `float`, `str`), plus default `warning_buffer_bps=0`.
3. **Evaluation Acceptance Scenarios**: Direct tests for every scenario in `spec.md` Section 5 (healthy mixed portfolio, warning band, liquidation with shortfall, exact required/warning boundary equality, zero warning buffer, empty positions + zero loan, per-position floor truncation).
4. **Edge Cases & Exact Integer Precision**:
   - All five `AssetClass` weights individually verified.
   - `evaluate` rejection of negative/bool/non-int `loan_cents`.
   - Large monetary values exceeding IEEE-754 float53 precision (e.g., `10**18 + 1` cents) confirming exact integer conservation and `type(...) is int` on all numeric fields of `MarginSnapshot`.
   - `maintenance_bps + warning_buffer_bps > 10_000` (e.g., `maintenance_bps=10_000, warning_buffer_bps=10_000`).
