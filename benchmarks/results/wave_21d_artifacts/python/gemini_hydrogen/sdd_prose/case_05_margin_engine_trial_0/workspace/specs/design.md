# design.md
# Margin Engine Design

## 1. Architecture & Module Layout

The `margin_engine` package implements a deterministic, integer-exact collateralized loan margin evaluation engine targeting Python 3.14. Responsibilities are separated into two cohesive source modules and a dedicated `pytest` suite:

```
src/
  margin_engine/
    __init__.py
    contracts.py      # Domain enums and strict Pydantic v2 data models
    evaluator.py      # Basis-point lookup table and MarginPolicyEvaluator
tests/
  test_margin_engine.py  # Unit tests covering normal flows, edge cases, and validation
```

### Dependency Direction

- `margin_engine.contracts` depends only on the Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`, `Field`). It has no internal dependencies.
- `margin_engine.evaluator` imports `AssetClass`, `CollateralPosition`, `MarginSnapshot`, and `MarginStatus` from `margin_engine.contracts`.
- `tests/test_margin_engine.py` exercises the public API of both `margin_engine.contracts` and `margin_engine.evaluator`.

### Design Principles

- **Zero Floating-Point Arithmetic**: All cent values, basis-point weights, margin thresholds, and shortfalls use Python `int` arithmetic with floor division (`// 10_000`). `float` is never used.
- **Strict Input Containment**: All Pydantic models configure `ConfigDict(extra="forbid")` to reject unexpected fields, and `CollateralPosition.market_value_cents` enforces `Field(ge=0)`.
- **Lookup-Driven Weighting**: Asset class weights are stored in `ASSET_WEIGHT_BPS: dict[AssetClass, int]` rather than conditional `if/elif` chains.

---

## 2. Exact Public Type, Enum, Constant & Function Definitions

### `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps
    TREASURY = "treasury"    # 9_500 bps
    CORP_BOND = "corp_bond"  # 8_000 bps
    EQUITY = "equity"        # 7_000 bps
    CRYPTO = "crypto"        # 4_000 bps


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

### `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

ASSET_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...
    def evaluate(
        self, positions: tuple[CollateralPosition, ...], loan_cents: int
    ) -> MarginSnapshot: ...
```

---

## 3. Algorithms & Control Flow

### 3.1 `MarginPolicyEvaluator.__init__`

1. Validate `maintenance_bps`: must satisfy `1 <= maintenance_bps <= 10_000`. Otherwise raise a descriptive `ValueError`.
2. Validate `warning_buffer_bps`: must satisfy `0 <= warning_buffer_bps <= 10_000`. Otherwise raise a descriptive `ValueError`.
3. Store `self.maintenance_bps = maintenance_bps` and `self.warning_buffer_bps = warning_buffer_bps`.

### 3.2 `MarginPolicyEvaluator.evaluate`

Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Loan Validation**:
   - If `loan_cents < 0`, raise a descriptive `ValueError`.

2. **Per-Position Weighting & Portfolio Aggregation**:
   - For each `p` in `positions`, resolve `bps = ASSET_WEIGHT_BPS[p.asset_class]`.
   - Compute each position's effective collateral via exact integer floor division:
     ```python
     (p.market_value_cents * bps) // 10_000
     ```
   - Sum across all positions:
     ```python
     effective_collateral_cents = sum(
         (p.market_value_cents * ASSET_WEIGHT_BPS[p.asset_class]) // 10_000
         for p in positions
     )
     ```
   - When `positions` is empty `()`, `effective_collateral_cents` evaluates to `0`.
   - Note: Floor truncation is applied **per position** before summation (e.g., `10_001` in `TREASURY` yields `9_500`, `10_001` in `CORP_BOND` yields `8_000`, total `17_500`).

3. **Required Margin & Warning Threshold**:
   - Compute exact integer thresholds:
     ```python
     required_margin_cents = (loan_cents * self.maintenance_bps) // 10_000
     warn = (loan_cents * (self.maintenance_bps + self.warning_buffer_bps)) // 10_000
     ```
   - When `loan_cents == 0`, both `required_margin_cents` and `warn` equal `0`.

4. **Shortfall Calculation**:
   ```python
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```

5. **Status Classification**:
   - Evaluate mutually exclusive integer comparisons:
     - If `effective_collateral_cents < required_margin_cents`: `status = MarginStatus.LIQUIDATE`
     - Else if `effective_collateral_cents < warn`: `status = MarginStatus.WARNING`
     - Else (`effective_collateral_cents >= warn`): `status = MarginStatus.HEALTHY`
   - Notice that when `warning_buffer_bps == 0`, `warn == required_margin_cents`, so the `WARNING` band `[required_margin_cents, warn)` is empty and `effective_collateral_cents == required_margin_cents` classifies as `MarginStatus.HEALTHY`.

6. **Return Snapshot**:
   - Construct and return `MarginSnapshot(effective_collateral_cents=effective_collateral_cents, required_margin_cents=required_margin_cents, shortfall_cents=shortfall_cents, status=status)`.

### 3.3 Complexity & Boundedness

- Time complexity is $O(N)$ where $N = \text{len}(positions)$, bounded by the finite tuple input.
- Space complexity is $O(1)$ auxiliary memory.

---

## 4. Error-Handling & Validation Behavior

| Failure Condition | Component | Exception Type | Behavior |
| :--- | :--- | :--- | :--- |
| `maintenance_bps < 1` or `maintenance_bps > 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Fail fast with descriptive message including the invalid value and allowed range `1..10_000`. |
| `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` | Fail fast with descriptive message including the invalid value and allowed range `0..10_000`. |
| `loan_cents < 0` | `MarginPolicyEvaluator.evaluate` | `ValueError` | Fail fast with descriptive message indicating `loan_cents` must be non-negative. |
| `market_value_cents < 0` | `CollateralPosition` | `pydantic.ValidationError` (`ValueError`) | Rejected by `Field(ge=0)`. |
| Unexpected extra fields on model | `CollateralPosition` / `MarginSnapshot` | `pydantic.ValidationError` (`ValueError`) | Rejected by `ConfigDict(extra="forbid")`. |
| Invalid `AssetClass` or `MarginStatus` value | `CollateralPosition` / `MarginSnapshot` | `pydantic.ValidationError` (`ValueError`) | Rejected by `StrEnum` validation. |

No exceptions are silently caught or swallowed.

---

## 5. Verification Strategy (`tests/test_margin_engine.py`)

Unit tests using `pytest` will verify all EARS requirements and acceptance scenarios:

1. **Asset Class Weighting**: Verify each `AssetClass` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) applies its exact bps weight and floor-truncates odd cent values per position.
2. **Portfolio Status Bands**:
   - `HEALTHY`: `effective_collateral_cents >= warn` (`shortfall_cents == 0`), including exact boundary `effective_collateral_cents == warn` and `warning_buffer_bps == 0`.
   - `WARNING`: `required_margin_cents <= effective_collateral_cents < warn` (`shortfall_cents == 0`), including exact boundary `effective_collateral_cents == required_margin_cents` when `warning_buffer_bps > 0`.
   - `LIQUIDATE`: `effective_collateral_cents < required_margin_cents` (`shortfall_cents == required_margin_cents - effective_collateral_cents`).
3. **Edge Cases**:
   - Empty `positions = ()` with `loan_cents = 0` -> `HEALTHY`, `0` shortfall.
   - Empty `positions = ()` with `loan_cents > 0` -> `LIQUIDATE`, `shortfall_cents == required_margin_cents`.
   - Zero-value positions (`market_value_cents = 0`).
4. **Validation & Error Cases**:
   - `MarginPolicyEvaluator` with `maintenance_bps` in `{0, -1, 10_001}` raises `ValueError`.
   - `MarginPolicyEvaluator` with `warning_buffer_bps` in `{-1, 10_001}` raises `ValueError`.
   - `MarginPolicyEvaluator` boundary valid values (`maintenance_bps=1`, `maintenance_bps=10_000`, `warning_buffer_bps=0`, `warning_buffer_bps=10_000`) succeed.
   - `evaluate(..., loan_cents=-1)` raises `ValueError`.
   - `CollateralPosition` with `market_value_cents=-1` or extra fields raises `ValidationError`.
   - `MarginSnapshot` with extra fields raises `ValidationError`.
