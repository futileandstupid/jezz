# design.md
# Architecture & Design: Margin Policy Engine

## 1. Overview & Architectural Goals

The Margin Policy Engine implements deterministic, exact-integer collateral valuation and margin status evaluation in Python 3.14. The design enforces:

- **Zero floating-point arithmetic**: All basis-point (bps) weights, haircuts, thresholds, and shortfalls use integer multiplication and floor division (`// 10_000`).
- **Strict data contracts**: `pydantic.BaseModel` and `enum.StrEnum` enforce type safety, non-negative monetary bounds, and rejection of unexpected fields (`extra="forbid"`).
- **Cohesive separation of concerns**: Data contracts and static haircut lookup tables live in `src/margin_engine/contracts.py`; policy state and evaluation logic live in `src/margin_engine/evaluator.py`.

---

## 2. Module Architecture & File Layout

```
src/
  margin_engine/
    __init__.py          # Optional package marker / public re-exports
    contracts.py         # Enums, haircut lookup table, Pydantic models
    evaluator.py         # MarginPolicyEvaluator stateful policy engine
tests/
  test_margin_engine.py  # Pytest unit & boundary test suite
```

### Dependency Direction
- `margin_engine.evaluator` imports `AssetClass`, `ASSET_CLASS_HAIRCUT_BPS`, `BPS_DENOMINATOR`, `CollateralPosition`, `MarginSnapshot`, and `MarginStatus` from `margin_engine.contracts`.
- `margin_engine.contracts` has no internal dependencies (depends only on `enum`, `typing`, and `pydantic`).

---

## 3. Exact Public Definitions

### 3.1 `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from typing import Final
from pydantic import BaseModel, ConfigDict, Field

BPS_DENOMINATOR: Final[int] = 10_000


class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps
    TREASURY = "treasury"    # 9_500 bps
    CORP_BOND = "corp_bond"  # 8_000 bps
    EQUITY = "equity"        # 7_000 bps
    CRYPTO = "crypto"        # 4_000 bps


ASSET_CLASS_HAIRCUT_BPS: Final[dict[AssetClass, int]] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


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

#### Design Notes (`contracts.py`)
- **Lookup Table (`ASSET_CLASS_HAIRCUT_BPS`)**: Satisfies REQ-1 and Article VI by replacing conditional branching with an $O(1)$ dictionary lookup keyed by `AssetClass`.
- **Model Configuration (`extra="forbid"`, `frozen=True`)**: Satisfies Article IV by rejecting unexpected/malformed JSON fields at validation time and keeping value objects immutable.
- **Non-Negative Constraint**: `market_value_cents: int = Field(ge=0)` rejects negative collateral values via Pydantic `ValidationError`.

---

### 3.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    ASSET_CLASS_HAIRCUT_BPS,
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

---

## 4. Algorithms & Exact Arithmetic

### 4.1 Policy Initialization (`MarginPolicyEvaluator.__init__`)
1. Validate `maintenance_bps`: must be an `int` (excluding `bool`, since `isinstance(True, int)` is `True` in Python) and satisfy `1 <= maintenance_bps <= 10_000`. Otherwise raise `ValueError`.
2. Validate `warning_buffer_bps`: must be an `int` (excluding `bool`) and satisfy `0 <= warning_buffer_bps <= 10_000`. Otherwise raise `ValueError`.
3. Store `self.maintenance_bps = maintenance_bps` and `self.warning_buffer_bps = warning_buffer_bps`.

### 4.2 Margin Evaluation (`MarginPolicyEvaluator.evaluate`)
Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Loan Validation**:
   - If `isinstance(loan_cents, bool)` or not `isinstance(loan_cents, int)` or `loan_cents < 0`, raise `ValueError("loan_cents must be a non-negative integer")`.
2. **Effective Collateral Calculation** (per-position floor division, summed):
   ```python
   effective_collateral_cents = sum(
       (position.market_value_cents * ASSET_CLASS_HAIRCUT_BPS[position.asset_class])
       // BPS_DENOMINATOR
       for position in positions
   )
   ```
   - Empty `positions = ()` yields `0`.
   - Each position is floored independently before summation, matching REQ-4.
3. **Required Margin & Warning Threshold Calculation**:
   ```python
   required_margin_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
   warning_threshold_cents = (
       loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
   ) // BPS_DENOMINATOR
   ```
4. **Shortfall Calculation**:
   ```python
   shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
   ```
5. **Status Classification** (REQ-5):
   - If `effective_collateral_cents < required_margin_cents`: `status = MarginStatus.LIQUIDATE`
   - Else if `effective_collateral_cents < warning_threshold_cents`: `status = MarginStatus.WARNING`
   - Else: `status = MarginStatus.HEALTHY`
6. **Return**:
   - Construct and return `MarginSnapshot(effective_collateral_cents=..., required_margin_cents=..., shortfall_cents=..., status=status)`.

### 4.3 Boundary & Invariant Properties
- When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`. If `effective_collateral_cents == required_margin_cents`, the first branch (`< required_margin_cents`) and second branch (`< warning_threshold_cents`) are both `False`, yielding `MarginStatus.HEALTHY` and `shortfall_cents == 0`.
- No `float`, `Decimal`, or division `/` operator is used anywhere in the module.

---

## 5. Error-Handling Behavior

| Condition | Component | Exception Raised | Details |
|---|---|---|---|
| `maintenance_bps < 1` or `> 10_000` (or `bool`) | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid range `1..10_000` |
| `warning_buffer_bps < 0` or `> 10_000` (or `bool`) | `MarginPolicyEvaluator.__init__` | `ValueError` | Descriptive message stating valid range `0..10_000` |
| `loan_cents < 0` (or `bool`) | `MarginPolicyEvaluator.evaluate` | `ValueError` | Descriptive message stating `loan_cents >= 0` |
| `market_value_cents < 0` | `CollateralPosition` | `pydantic.ValidationError` | Enforced by `Field(ge=0)` |
| Unknown `asset_class` | `CollateralPosition` | `pydantic.ValidationError` | Enforced by `AssetClass(StrEnum)` |
| Unexpected JSON/dict fields | `CollateralPosition` / `MarginSnapshot` | `pydantic.ValidationError` | Enforced by `ConfigDict(extra="forbid")` |

---

## 6. Verification & Testing Plan (`tests/test_margin_engine.py`)

Unit tests using `pytest` will cover:
1. **Haircut Mapping**: Verify all five `AssetClass` members map to exact bps (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`).
2. **Contract Validation**:
   - Reject negative `market_value_cents`, unknown `asset_class`, and unexpected extra fields on `CollateralPosition` and `MarginSnapshot`.
3. **Policy Bounds**:
   - Reject `maintenance_bps` in `{0, -1, 10_001}` and `warning_buffer_bps` in `{-1, 10_001}` with `ValueError`.
   - Accept boundary values `maintenance_bps=1`, `maintenance_bps=10_000`, `warning_buffer_bps=0`, `warning_buffer_bps=10_000`.
4. **Evaluation Scenarios**:
   - Healthy mixed collateral (`CASH` + `EQUITY`) above warning threshold.
   - Warning state (`TREASURY`) strictly between `required_margin_cents` and `warning_threshold_cents`.
   - Liquidate state (`CRYPTO`) below `required_margin_cents` with exact `shortfall_cents`.
   - Exact boundary equality with `warning_buffer_bps=0` -> `HEALTHY`.
   - Empty `positions = ()` and `loan_cents = 0` -> all zeros, `HEALTHY`.
   - Integer floor division truncation (`market_value_cents = 1`, `loan_cents = 1`, `maintenance_bps = 3_333`) -> `0`, no float drift.
   - Negative `loan_cents = -1` raises `ValueError`.
