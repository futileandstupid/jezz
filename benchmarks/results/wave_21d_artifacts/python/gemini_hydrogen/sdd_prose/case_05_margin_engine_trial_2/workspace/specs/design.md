# Margin Engine Design (`design.md`)

## 1. Architecture Overview & Module Layout

The `margin_engine` package implements deterministic, exact-integer collateral valuation and margin policy evaluation. All monetary quantities are represented in integer cents and all rates in integer basis points (`10_000 bps == 100%`), strictly avoiding floating-point arithmetic.

### Target Files & Dependency Graph

- `src/margin_engine/contracts.py`: Defines domain enums (`AssetClass`, `MarginStatus`), Pydantic v2 data contracts (`CollateralPosition`, `MarginSnapshot`), and the basis-point constants/lookup table (`BPS_DENOMINATOR`, `ASSET_CLASS_ADVANCE_BPS`). Has no internal package dependencies.
- `src/margin_engine/evaluator.py`: Defines `MarginPolicyEvaluator`, which validates policy thresholds at construction time and evaluates collateral portfolios against a loan balance. Depends only on `margin_engine.contracts`.
- `tests/test_margin_engine.py`: `pytest` unit test suite verifying all EARS requirements (`REQ-1` through `REQ-6`), acceptance scenarios, and boundary/error conditions.

```
MarginPolicyEvaluator (evaluator.py)
        │
        ▼
contracts.py (AssetClass, MarginStatus, CollateralPosition, MarginSnapshot, ASSET_CLASS_ADVANCE_BPS)
```

---

## 2. Public Types, Constants & Contracts (`src/margin_engine/contracts.py`)

Target runtime: Python 3.14 with `pydantic` v2.

```python
from enum import StrEnum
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


ASSET_CLASS_ADVANCE_BPS: Final[dict[AssetClass, int]] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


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

### Contract Design Notes
- **Unexpected Field Rejection:** Both `CollateralPosition` and `MarginSnapshot` configure `ConfigDict(extra="forbid")` so unknown JSON/keyword fields immediately raise `pydantic.ValidationError` (a subclass of `ValueError`).
- **Non-Negative Market Value:** `CollateralPosition.market_value_cents` enforces `Field(ge=0)`.
- **Lookup Table Dispatch:** `ASSET_CLASS_ADVANCE_BPS` maps every `AssetClass` member to its integer advance rate in basis points, avoiding `if/elif` chains.

---

## 3. Evaluator Design & Algorithms (`src/margin_engine/evaluator.py`)

### Public Class & Method Signatures

```python
from margin_engine.contracts import (
    ASSET_CLASS_ADVANCE_BPS,
    BPS_DENOMINATOR,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)


class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

### Helper Validation

To enforce strict integer semantics (since `isinstance(True, int)` is `True` in Python), a small private validation helper `_require_int_in_range` (or `_validate_int`) checks:
1. `type(value) is int` (or `isinstance(value, int) and not isinstance(value, bool)`).
2. Bounds check (`min_val <= value <= max_val` when bounded, or `value >= 0` for `loan_cents`).

### Construction (`__init__`)
1. Validate `maintenance_bps`: must be an `int` (not `bool`) within `1..10_000` inclusive; otherwise raise `ValueError`.
2. Validate `warning_buffer_bps`: must be an `int` (not `bool`) within `0..10_000` inclusive; otherwise raise `ValueError`.
3. Store `_maintenance_bps` and `_warning_buffer_bps` as immutable-by-convention private attributes (or expose read-only properties if needed).

### Evaluation Algorithm (`evaluate`)

Given `positions: tuple[CollateralPosition, ...]` and `loan_cents: int`:

1. **Input Validation:**
   - Verify `loan_cents` is an `int` (not `bool`) and `loan_cents >= 0`; otherwise raise `ValueError`.
2. **Effective Collateral Valuation (`REQ-1`, `REQ-6`):**
   - Compute per-position haircutted value via integer floor division and sum:
     ```python
     effective_collateral_cents = sum(
         (position.market_value_cents * ASSET_CLASS_ADVANCE_BPS[position.asset_class])
         // BPS_DENOMINATOR
         for position in positions
     )
     ```
   - If `positions` is empty `()`, `effective_collateral_cents` evaluates to `0`.
3. **Margin & Warning Thresholds (`REQ-2`, `REQ-6`):**
   - Compute exact integer thresholds:
     ```python
     required_margin_cents = (loan_cents * self._maintenance_bps) // BPS_DENOMINATOR
     warning_threshold_cents = (
         loan_cents * (self._maintenance_bps + self._warning_buffer_bps)
     ) // BPS_DENOMINATOR
     ```
   - If `loan_cents == 0`, both `required_margin_cents` and `warning_threshold_cents` evaluate to `0`.
4. **Shortfall & Status Classification (`REQ-3`):**
   - `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`
   - Classify `status`:
     - If `effective_collateral_cents < required_margin_cents` -> `MarginStatus.LIQUIDATE`
     - Else if `effective_collateral_cents < warning_threshold_cents` -> `MarginStatus.WARNING`
     - Else -> `MarginStatus.HEALTHY`
   - Note: When `warning_buffer_bps == 0`, `warning_threshold_cents == required_margin_cents`, so `required_margin_cents <= effective_collateral_cents < warning_threshold_cents` is always `False`, collapsing the warning band.
5. **Return Snapshot:**
   - Return `MarginSnapshot(effective_collateral_cents=..., required_margin_cents=..., shortfall_cents=..., status=...)`.

### Complexity
- **Time Complexity:** $O(N)$ where $N = \text{len}(positions)$.
- **Space Complexity:** $O(1)$ auxiliary memory.

---

## 4. Error Handling & Invariants

| Condition | Trigger | Exception Raised |
|---|---|---|
| Non-int or `bool` `maintenance_bps` | `maintenance_bps=True`, `5000.0`, `"5000"` | `ValueError` |
| Out-of-range `maintenance_bps` | `maintenance_bps < 1` or `> 10_000` | `ValueError` |
| Non-int or `bool` `warning_buffer_bps` | `warning_buffer_bps=False`, `0.5` | `ValueError` |
| Out-of-range `warning_buffer_bps` | `warning_buffer_bps < 0` or `> 10_000` | `ValueError` |
| Invalid `loan_cents` | `loan_cents < 0`, `bool`, or non-`int` | `ValueError` |
| Negative `market_value_cents` | `CollateralPosition(..., market_value_cents=-1)` | `pydantic.ValidationError` (`ValueError`) |
| Unexpected JSON/model fields | `CollateralPosition(..., foo="bar")` | `pydantic.ValidationError` (`ValueError`) |

### Core Invariants
- **Zero Floating-Point Arithmetic:** No `float` types or `/` division operators are used anywhere in valuation or threshold logic; only integer `*` and `// 10_000`.
- **Fail-Fast:** Invalid inputs raise descriptive `ValueError` / `ValidationError` exceptions immediately without silent fallbacks.
- **Determinism:** Evaluation is pure and stateless with respect to `MarginPolicyEvaluator` configuration.

---

## 5. Verification Strategy (`tests/test_margin_engine.py`)

Unit tests in `tests/test_margin_engine.py` will cover:
1. **Mixed Asset Class Portfolio (`REQ-1`, `REQ-2`, `REQ-3`):** Healthy portfolio across `CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, and `CRYPTO` verifying exact `effective_collateral_cents`, `required_margin_cents`, `shortfall_cents == 0`, and `MarginStatus.HEALTHY`.
2. **Warning Band (`REQ-3`):** Portfolio with `req <= eff < warn` yielding `shortfall_cents == 0` and `MarginStatus.WARNING`.
3. **Liquidation & Shortfall (`REQ-3`):** Portfolio with `eff < req` yielding `shortfall_cents == req - eff` and `MarginStatus.LIQUIDATE`.
4. **Integer Floor Truncation (`REQ-1`, `REQ-2`):** Odd cent values (e.g., `market_value_cents=3` on `TREASURY`, `loan_cents=1`) verifying exact floor truncation without rounding.
5. **Zero Warning Buffer Boundary (`REQ-3`):** `warning_buffer_bps=0` with `eff == req` verifying `MarginStatus.HEALTHY`.
6. **Empty Portfolio & Zero Loan (`REQ-6`):** `positions=()` and `loan_cents=0` edge cases.
7. **Validation & Bounds (`REQ-4`, `REQ-5`):** Out-of-range and `bool`/non-`int` parameters for `MarginPolicyEvaluator`, negative `loan_cents`, negative `market_value_cents`, and unexpected fields on `CollateralPosition` and `MarginSnapshot`.