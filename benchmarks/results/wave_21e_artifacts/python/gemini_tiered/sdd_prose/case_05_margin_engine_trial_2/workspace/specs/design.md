# Margin Engine Design (`design.md`)

## 1. Architecture & Module Layout

The `margin_engine` package implements deterministic, exact-integer collateral valuation and maintenance margin evaluation targeting **Python 3.14** and **Pydantic v2**.

### 1.1 Directory & File Structure

```text
src/
  margin_engine/
    __init__.py          # Public package exports
    contracts.py         # Enums, Pydantic v2 data contracts, and weight lookup table
    evaluator.py         # MarginPolicyEvaluator cohesive policy evaluation engine
tests/
  test_margin_engine.py  # Comprehensive pytest unit & boundary test suite
```

### 1.2 Dependency Flow

```text
tests/test_margin_engine.py
        │
        ├──► margin_engine.evaluator (MarginPolicyEvaluator)
        │            │
        │            ▼
        └──► margin_engine.contracts (AssetClass, MarginStatus, CollateralPosition,
                                      MarginSnapshot, COLLATERAL_WEIGHT_BPS, BPS_DENOMINATOR)
```

- **`contracts.py`** has zero internal dependencies and depends only on Python standard library (`enum.StrEnum`, `types.MappingProxyType`, `typing.Final`, `collections.abc.Mapping`) and `pydantic` (`BaseModel`, `ConfigDict`, `Field`).
- **`evaluator.py`** depends solely on `contracts.py` and contains a single cohesive class, `MarginPolicyEvaluator`, with no unrelated stateless utility methods.
- **`__init__.py`** re-exports the public symbols (`AssetClass`, `MarginStatus`, `CollateralPosition`, `MarginSnapshot`, `MarginPolicyEvaluator`) for convenient package-level imports.

---

## 2. Public Types, Enums & Data Contracts (`src/margin_engine/contracts.py`)

### 2.1 Constants & Immutable Lookup Table

To satisfy **Article III** (exact integer arithmetic) and **Article VI** (lookup table over `if/elif` chains), basis-point scaling and asset-class collateral weights are defined as immutable module-level constants:

```python
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final
from pydantic import BaseModel, ConfigDict, Field

BPS_DENOMINATOR: Final[int] = 10_000
```

### 2.2 Enums

```python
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

### 2.3 Collateral Weight Lookup Table

```python
COLLATERAL_WEIGHT_BPS: Final[Mapping[AssetClass, int]] = MappingProxyType({
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
})
```

- Wrapping the dictionary in `MappingProxyType` prevents accidental runtime mutation of haircut weights.
- Every `AssetClass` member is guaranteed to have an exact integer weight in `0..10_000` bps.

### 2.4 Pydantic v2 Data Models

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

#### Contract Design Notes
- `ConfigDict(extra="forbid")` enforces **Article IV** and **REQ-005**, causing Pydantic to raise `ValidationError` whenever unexpected or misspelled fields are supplied (either via constructor kwargs or JSON deserialization via `model_validate_json`).
- `Field(ge=0)` on `CollateralPosition.market_value_cents` enforces **REQ-006**, rejecting negative valuations at model construction time.
- All monetary fields are exact `int` values denominated in cents.

---

## 3. Policy Evaluator Design (`src/margin_engine/evaluator.py`)

### 3.1 Class Signature & Responsibilities

`MarginPolicyEvaluator` encapsulates a single cohesive responsibility: storing validated margin policy ratios (`maintenance_bps`, `warning_buffer_bps`) and evaluating a tuple of collateral positions against a loan balance to produce a `MarginSnapshot`.

```python
from margin_engine.contracts import (
    BPS_DENOMINATOR,
    COLLATERAL_WEIGHT_BPS,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        ...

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

### 3.2 Parameter Validation Helper Logic

In Python, `bool` is a subclass of `int` (`isinstance(True, int) is True`). Therefore, integer validation MUST explicitly reject `bool` instances before range checks:

- **`maintenance_bps`** (REQ-008):
  - Reject if `isinstance(maintenance_bps, bool) or not isinstance(maintenance_bps, int)` -> `ValueError("maintenance_bps must be an integer between 1 and 10_000")`.
  - Reject if `not (1 <= maintenance_bps <= BPS_DENOMINATOR)` -> `ValueError(f"maintenance_bps must be between 1 and {BPS_DENOMINATOR}, got {maintenance_bps}")`.
- **`warning_buffer_bps`** (REQ-009):
  - Reject if `isinstance(warning_buffer_bps, bool) or not isinstance(warning_buffer_bps, int)` -> `ValueError("warning_buffer_bps must be an integer between 0 and 10_000")`.
  - Reject if `not (0 <= warning_buffer_bps <= BPS_DENOMINATOR)` -> `ValueError(f"warning_buffer_bps must be between 0 and {BPS_DENOMINATOR}, got {warning_buffer_bps}")`.
- **`loan_cents`** (REQ-010):
  - Reject if `isinstance(loan_cents, bool) or not isinstance(loan_cents, int)` -> `ValueError("loan_cents must be a non-negative integer")`.
  - Reject if `loan_cents < 0` -> `ValueError(f"loan_cents must be >= 0, got {loan_cents}")`.

---

## 4. Algorithms & Exact Integer Arithmetic

All calculations use Python arbitrary-precision `int` arithmetic with floor division (`// 10_000`). No `float` values or `/` division operators are used anywhere in the module (**REQ-019**, **Article III**).

### 4.1 Evaluation Algorithm (`MarginPolicyEvaluator.evaluate`)

Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Validate `loan_cents`**:
   - Ensure `loan_cents` is a non-boolean `int` and `loan_cents >= 0`; otherwise raise `ValueError`.
2. **Compute Effective Collateral (Per-Position Floor Truncation)** (REQ-011, REQ-012):
   ```python
   effective_collateral_cents = sum(
       (position.market_value_cents * COLLATERAL_WEIGHT_BPS[position.asset_class])
       // BPS_DENOMINATOR
       for position in positions
   )
   ```
   - Each position's weighted value is truncated independently via `// 10_000` before summing. This ensures deterministic, conservative per-position valuation (e.g., two 1-cent `TREASURY` positions yield `0 + 0 = 0`, not `1`).
   - Time complexity: $O(n)$ where $n = \text{len}(positions)$, bounded strictly by the finite input tuple (**Article V**).
   - Space complexity: $O(1)$ auxiliary memory.
3. **Compute Margin & Warning Thresholds** (REQ-013, REQ-014):
   ```python
   required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
   warning_threshold_cents = (
       loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
   ) // BPS_DENOMINATOR
   ```
   - Notice that because `warning_buffer_bps >= 0` and `loan_cents >= 0`, the invariant `warning_threshold_cents >= required_margin_cents` always holds.
   - When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, naturally collapsing the warning band to empty.
4. **Compute Shortfall** (REQ-015):
   ```python
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```
5. **Classify Margin Status** (REQ-016, REQ-017, REQ-018):
   ```python
   if effective_collateral_cents < required_margin_cents:
       status = MarginStatus.LIQUIDATE
   elif effective_collateral_cents < warning_threshold_cents:
       status = MarginStatus.WARNING
   else:
       status = MarginStatus.HEALTHY
   ```
   - Boundary verification:
     - `effective_collateral_cents < required_margin_cents` $\implies$ `LIQUIDATE` and `shortfall_cents > 0`.
     - `required_margin_cents <= effective_collateral_cents < warning_threshold_cents` $\implies$ `WARNING` and `shortfall_cents == 0`.
     - `effective_collateral_cents >= warning_threshold_cents` $\implies$ `HEALTHY` and `shortfall_cents == 0`.
     - When `loan_cents == 0` and `positions == ()`: `effective = 0`, `required = 0`, `warning = 0` $\implies$ `shortfall = 0`, `status = HEALTHY`.
6. **Construct and Return Snapshot**:
   ```python
   return MarginSnapshot(
       effective_collateral_cents=effective_collateral_cents,
       required_margin_cents=required_margin_cents,
       shortfall_cents=shortfall_cents,
       status=status,
   )
   ```

---

## 5. Error Handling & Security Behavior

| Input / Condition | Layer | Exception Raised | Rationale |
| --- | --- | --- | --- |
| Unknown/extra field on `CollateralPosition` or `MarginSnapshot` | Pydantic (`extra="forbid"`) | `pydantic.ValidationError` | Blocks unexpected/malformed JSON payloads (REQ-005, Article IV) |
| Invalid `asset_class` or `status` enum value | Pydantic (`StrEnum`) | `pydantic.ValidationError` | Rejects unrecognized asset classes/statuses (REQ-001, REQ-002) |
| `CollateralPosition.market_value_cents < 0` | Pydantic (`Field(ge=0)`) | `pydantic.ValidationError` | Prevents negative collateral valuation (REQ-006) |
| `maintenance_bps < 1` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Enforces valid policy ratio `1..10_000` (REQ-008) |
| `maintenance_bps` is `bool` or non-`int` | `MarginPolicyEvaluator.__init__` | `ValueError` | Prevents `True`/`False` coercion to `1`/`0` (REQ-008) |
| `warning_buffer_bps < 0` or `> 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Enforces valid buffer ratio `0..10_000` (REQ-009) |
| `warning_buffer_bps` is `bool` or non-`int` | `MarginPolicyEvaluator.__init__` | `ValueError` | Prevents `True`/`False` coercion (REQ-009) |
| `loan_cents < 0` or `bool` or non-`int` | `MarginPolicyEvaluator.evaluate` | `ValueError` | Prevents negative or non-integer loan balances (REQ-010) |

No exceptions are swallowed anywhere in the codebase (**Article V**).

---

## 6. Verification & Test Strategy (`tests/test_margin_engine.py`)

The `pytest` suite will cover all acceptance scenarios and edge cases:

1. **Contract & Enum Tests**:
   - Verify exact `AssetClass` and `MarginStatus` string values.
   - Verify `COLLATERAL_WEIGHT_BPS` covers every `AssetClass` with exact expected weights (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`).
   - Verify `CollateralPosition` and `MarginSnapshot` reject unexpected extra fields via both constructor and `model_validate_json` (`ValidationError`).
   - Verify `CollateralPosition` rejects `market_value_cents < 0` (`ValidationError`) and accepts `market_value_cents == 0`.
2. **Evaluator Initialization Validation Tests**:
   - Parameterized tests rejecting `maintenance_bps` in `{0, -1, 10_001, True, False}` with `ValueError`.
   - Parameterized tests rejecting `warning_buffer_bps` in `{-1, 10_001, True, False}` with `ValueError`.
   - Boundary acceptance tests for `maintenance_bps` in `{1, 10_000}` and `warning_buffer_bps` in `{0, 10_000}`.
3. **Evaluation Input Validation Tests**:
   - Reject `loan_cents` in `{-1, -100_000, True, False}` with `ValueError`.
4. **Acceptance Scenario & Status Transition Tests**:
   - Healthy portfolio above warning threshold (`CASH` + `EQUITY`).
   - Warning state between `required_margin_cents` and `warning_threshold_cents` (`CRYPTO`).
   - Liquidation state with positive shortfall (`CORP_BOND`).
   - Exact boundary transitions at `req - 1` (`LIQUIDATE`, `shortfall=1`), `req` (`WARNING`, `shortfall=0`), `warn - 1` (`WARNING`, `shortfall=0`), and `warn` (`HEALTHY`, `shortfall=0`).
   - Zero `warning_buffer_bps` default collapsing warning band (`effective == req` -> `HEALTHY`).
5. **Exact Integer Arithmetic & Edge Case Tests**:
   - Per-position floor truncation conservation (two 1-cent `TREASURY` positions -> `effective_collateral_cents == 0`).
   - Empty portfolio with `loan_cents == 0` (`HEALTHY`) vs `loan_cents > 0` (`LIQUIDATE`).
   - Very large integer values (e.g., `10**18` cents) demonstrating absence of IEEE-754 float precision loss.
   - All five asset classes individually and combined in a single portfolio.

---

## 7. Requirements Traceability Matrix

| Requirement | Design Element |
| --- | --- |
| REQ-001, REQ-002 | `AssetClass(StrEnum)`, `MarginStatus(StrEnum)` in `contracts.py` |
| REQ-003, REQ-004 | `CollateralPosition(BaseModel)`, `MarginSnapshot(BaseModel)` in `contracts.py` |
| REQ-005, REQ-006 | `ConfigDict(extra="forbid")`, `Field(ge=0)` on `market_value_cents` |
| REQ-007, REQ-008, REQ-009 | `MarginPolicyEvaluator.__init__` with explicit `bool` exclusion and range checks |
| REQ-010 | `MarginPolicyEvaluator.evaluate` `loan_cents` validation |
| REQ-011 | `COLLATERAL_WEIGHT_BPS` `MappingProxyType` lookup table |
| REQ-012, REQ-013, REQ-014, REQ-015, REQ-019 | Exact integer `// 10_000` formulas in `MarginPolicyEvaluator.evaluate` |
| REQ-016, REQ-017, REQ-018 | 3-way threshold classification (`LIQUIDATE` / `WARNING` / `HEALTHY`) |
