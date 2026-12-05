# design.md
# Design: bps_split

## 1. Architecture & Module Layout

The `bps_split` package is organized into two cohesive runtime modules and one unit test module targeting Python 3.14:

```
src/
  bps_split/
    __init__.py
    contracts.py   # Domain enums, Pydantic models, and tier-to-bps lookup table
    allocator.py   # Exact-integer fee deduction and weighted pro-rata allocator
tests/
  test_bps_split.py  # Pytest suite covering normal flows, tiers, remainders, and errors
```

### Responsibilities
- **`src/bps_split/contracts.py`**: Defines the public data contracts (`FeeTier`, `SplitAllocation`) and the immutable basis-point lookup mapping (`TIER_BPS`). Contains no business-logic side effects.
- **`src/bps_split/allocator.py`**: Implements input validation and deterministic exact-integer allocation via `allocate_payout`, returning a validated `SplitAllocation` instance.
- **`tests/test_bps_split.py`**: Verifies all EARS requirements and acceptance scenarios with `pytest`.

---

## 2. Public Types, Enums, & Function Definitions

### `src/bps_split/contracts.py`

```python
from enum import StrEnum
from types import MappingProxyType
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


TIER_BPS: MappingProxyType[FeeTier, int] = MappingProxyType({
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
})


class SplitAllocation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

**Design Notes:**
- `FeeTier` inherits from `enum.StrEnum` with exact member names and lowercase string values.
- `TIER_BPS` uses a `MappingProxyType` lookup table instead of an `if/elif` chain (Article VI), guaranteeing O(1) lookup and preventing runtime mutation.
- `SplitAllocation` uses `pydantic.BaseModel` with `frozen=True` and `extra="forbid"` so allocation results are immutable and reject unexpected fields (Article IV).

### `src/bps_split/allocator.py`

```python
from bps_split.contracts import TIER_BPS, FeeTier, SplitAllocation

BPS_DENOMINATOR: int = 10_000


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

---

## 3. Algorithms & Data Flow

All monetary calculations use exact Python integer arithmetic (`*`, `//`, `+`, `-`). Floating-point operations (`float`, `/`) are strictly prohibited.

### Step 1: Input Validation
1. Reject `gross_cents < 0` with `ValueError`.
2. Reject empty `weights` (`len(weights) == 0`) with `ValueError`.
3. Reject any non-positive weight (`any(w <= 0 for w in weights)`) with `ValueError`.
4. Resolve `tier_bps` from `TIER_BPS` (raising `ValueError` if `tier` is not a valid `FeeTier`).

### Step 2: Exact Fee & Net Computation
```python
fee_cents = (gross_cents * tier_bps) // 10_000
net_cents = gross_cents - fee_cents
```
- Because `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, `0 <= fee_cents <= gross_cents` and `net_cents >= 0`.
- `fee_cents + net_cents == gross_cents` holds identically.

### Step 3: Weighted Pro-Rata Split & Remainder Distribution
```python
total_weight = sum(weights)
base_shares = [(net_cents * w) // total_weight for w in weights]
remainder = net_cents - sum(base_shares)
shares_cents = tuple(
    base + (1 if idx < remainder else 0)
    for idx, base in enumerate(base_shares)
)
```
- Since `base_i = floor(net_cents * w_i / total_weight)`, we have `0 <= remainder < len(weights)`.
- Distributing `+1` cent to indices `0 .. remainder - 1` guarantees:
  - `sum(shares_cents) == net_cents`
  - `fee_cents + sum(shares_cents) == gross_cents` (strict cent conservation)
  - Deterministic allocation with no floating-point drift.

### Step 4: Return Contract
Construct and return:
```python
return SplitAllocation(
    fee_cents=fee_cents,
    net_cents=net_cents,
    shares_cents=shares_cents,
)
```

---

## 4. Error-Handling Behavior

All invalid inputs fail fast with a descriptive `ValueError` (Article V); no exceptions are swallowed.

| Condition | Exception | Message Pattern |
| --- | --- | --- |
| `gross_cents < 0` | `ValueError` | `"gross_cents must be non-negative, got {gross_cents}"` |
| `len(weights) == 0` | `ValueError` | `"weights must be a non-empty tuple of positive integers"` |
| Any `w <= 0` in `weights` | `ValueError` | `"all weights must be positive integers, got {weights}"` |
| `tier` not in `TIER_BPS` | `ValueError` | `"unsupported fee tier: {tier!r}"` |

---

## 5. Verification Plan (`tests/test_bps_split.py`)

Unit tests using `pytest` will cover:
1. **Standard weighted split with remainder:** `gross_cents=10_000`, `FeeTier.RETAIL`, `weights=(1, 1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3322, 3322, 3321)`.
2. **Internal tier zero fee:** `gross_cents=1_000`, `FeeTier.INTERNAL`, `weights=(3, 7)` -> `fee_cents=0`, `net_cents=1_000`, `shares_cents=(300, 700)`.
3. **Zero gross cents:** `gross_cents=0`, `FeeTier.PRIME`, `weights=(2, 3)` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
4. **All five fee tiers:** `gross_cents=10_000`, `weights=(1,)` across `RETAIL` (35), `PLUS` (20), `PRIME` (10), `SOVEREIGN` (3), and `INTERNAL` (0).
5. **Conservation invariant:** Assert `result.fee_cents + sum(result.shares_cents) == gross_cents` across varied prime/odd gross amounts and weights.
6. **Error cases (`pytest.raises(ValueError)`):**
   - Negative `gross_cents` (`-1`).
   - Empty `weights` (`()`).
   - Zero or negative element in `weights` (`(2, 0)`, `(2, -1)`).
