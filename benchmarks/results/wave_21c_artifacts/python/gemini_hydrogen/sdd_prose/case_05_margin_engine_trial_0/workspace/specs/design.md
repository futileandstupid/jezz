# Margin Engine Design (`design.md`)

## 1. Architecture Overview

The `margin_engine` package implements deterministic, exact-integer collateral valuation and margin policy evaluation targeting Python 3.14. All monetary quantities are represented as integer cents (`int`), and all haircut/margin ratios are represented as integer basis points (`bps`, where `10_000 bps = 100%`).

### Module Layout

- `src/margin_engine/__init__.py`: Package marker.
- `src/margin_engine/contracts.py`: Strict Pydantic v2 data models (`CollateralPosition`, `MarginSnapshot`) and `StrEnum` domain enumerations (`AssetClass`, `MarginStatus`).
- `src/margin_engine/evaluator.py`: Haircut lookup table (`ASSET_CLASS_WEIGHT_BPS`) and `MarginPolicyEvaluator` implementing policy validation, effective collateral aggregation, threshold calculation, and status classification.
- `tests/test_margin_engine.py`: `pytest` unit test suite covering all EARS requirements (`REQ-001` through `REQ-007`), acceptance scenarios, boundary conditions, and error paths.

### Dependency Direction

`evaluator.py` -> `contracts.py` (unidirectional; `contracts.py` has no dependency on `evaluator.py`).

---

## 2. Public Types, Enums, and Signatures

### 2.1 `src/margin_engine/contracts.py`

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

**Design Notes (Contracts):**
- `ConfigDict(extra="forbid")` ensures any unexpected JSON/keyword fields on `CollateralPosition` or `MarginSnapshot` fail fast with `pydantic.ValidationError` (Article IV / `REQ-002`).
- `Field(ge=0)` on `market_value_cents` enforces non-negative integer cent values at construction time (`REQ-002`).

### 2.2 `src/margin_engine/evaluator.py`

```python
from typing import Final
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

BPS_DENOMINATOR: Final[int] = 10_000

ASSET_CLASS_WEIGHT_BPS: Final[dict[AssetClass, int]] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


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

## 3. Algorithms & Core Logic

### 3.1 Haircut Lookup (`REQ-001`)
`ASSET_CLASS_WEIGHT_BPS` maps each `AssetClass` enum member directly to its integer basis-point weight (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`), avoiding `if/elif` chains (Article VI).

### 3.2 Effective Collateral Aggregation (`REQ-005`)
For `positions: tuple[CollateralPosition, ...]`, each position's effective contribution is computed independently via integer floor division and summed:

```python
effective_collateral_cents = sum(
    (position.market_value_cents * ASSET_CLASS_WEIGHT_BPS[position.asset_class])
    // BPS_DENOMINATOR
    for position in positions
)
```

- No `float` arithmetic is used anywhere (Article III).
- Empty `positions` (`()`) naturally evaluates to `0`.

### 3.3 Margin Thresholds & Shortfall (`REQ-006`)
Given `loan_cents >= 0`:

```python
required_margin_cents = (loan_cents * self.maintenance_bps) // BPS_DENOMINATOR
warning_threshold_cents = (
    loan_cents * (self.maintenance_bps + self.warning_buffer_bps)
) // BPS_DENOMINATOR
shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)
```

- Floor division (`// 10_000`) guarantees deterministic, exact-integer thresholds.
- When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`.

### 3.4 Status Classification (`REQ-007`)
Status is determined by comparing `effective_collateral_cents` (`eff`) against `required_margin_cents` (`req`) and `warning_threshold_cents` (`warn`):

```python
if effective_collateral_cents < required_margin_cents:
    status = MarginStatus.LIQUIDATE
elif effective_collateral_cents < warning_threshold_cents:
    status = MarginStatus.WARNING
else:
    status = MarginStatus.HEALTHY
```

Note that when `eff == req` and `warning_buffer_bps == 0`, `warn == req`, so `eff < warn` is `False` and `status` resolves to `MarginStatus.HEALTHY` (matching the boundary equality acceptance scenario).

---

## 4. Error Handling & Validation Behavior

| Condition | Location | Exception Raised | Requirement |
| :--- | :--- | :--- | :--- |
| `maintenance_bps < 1` or `maintenance_bps > 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` with descriptive message | `REQ-003` |
| `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` | `MarginPolicyEvaluator.__init__` | `ValueError` with descriptive message | `REQ-003` |
| `loan_cents < 0` | `MarginPolicyEvaluator.evaluate` | `ValueError` with descriptive message | `REQ-004` |
| `market_value_cents < 0` | `CollateralPosition(...)` | `pydantic.ValidationError` | `REQ-002` |
| Unexpected extra field on model | `CollateralPosition(...)` / `MarginSnapshot(...)` | `pydantic.ValidationError` | `REQ-002` |

All validation errors fail fast without silent exception suppression (Article V).

---

## 5. Verification Plan (`tests/test_margin_engine.py`)

Unit tests in `tests/test_margin_engine.py` will verify:
1. **Haircut Weights**: Each `AssetClass` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) produces exact expected integer floor-divided values.
2. **Acceptance Scenarios**:
   - Healthy multi-asset portfolio (`CASH` + `EQUITY`).
   - Warning band (`CORP_BOND` between `req` and `warn`).
   - Liquidation (`CRYPTO` below `req`, exact `shortfall_cents`).
   - Boundary equality (`positions=()`, `loan_cents=0`, `warning_buffer_bps=0`).
3. **Boundary & Integer Truncation**: Odd cent values where `(market_value_cents * bps) % 10_000 != 0` confirm floor division without float rounding.
4. **Validation & Error Paths**:
   - `maintenance_bps` at `0`, `-1`, `10_001` -> `ValueError` (and `1`, `10_000` succeed).
   - `warning_buffer_bps` at `-1`, `10_001` -> `ValueError` (and `0`, `10_000` succeed).
   - `loan_cents = -1` -> `ValueError`.
   - `CollateralPosition` with `market_value_cents = -1` or extra fields -> `pydantic.ValidationError`.
   - `MarginSnapshot` with extra fields -> `pydantic.ValidationError`.
