# Design Document: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Architecture Overview

`bps_split` is a lightweight, deterministic Python 3.14 package that computes basis-point (bps) platform fees and weighted pro-rata payout allocations using strictly exact integer arithmetic. It separates data contracts from allocation logic so domain models remain pure and serialization-safe while the allocator enforces financial conservation invariants.

### Module Architecture

```
src/bps_split/
├── __init__.py       # Public package re-exports (__all__)
├── contracts.py      # FeeTier StrEnum and SplitAllocation Pydantic model
└── allocator.py      # Constant bps lookup table and allocate_payout() algorithm
tests/
└── test_bps_split.py # Comprehensive pytest unit test suite
```

### Module Responsibilities & Dependencies

| Module | Responsibility | Internal Dependencies |
| :--- | :--- | :--- |
| `bps_split.contracts` | Defines `FeeTier` enum and `SplitAllocation` immutable/strict Pydantic model. | None |
| `bps_split.allocator` | Defines `BPS_DENOMINATOR`, `TIER_BPS` lookup table, input validation, and `allocate_payout()`. | `bps_split.contracts` |
| `bps_split.__init__` | Exposes `FeeTier`, `SplitAllocation`, and `allocate_payout` at the package root. | `bps_split.contracts`, `bps_split.allocator` |
| `tests.test_bps_split` | Verifies all fee tiers, exact conservation, remainder assignment, large integers, and validation errors. | `bps_split` |

---

## 2. Exact Public Type, Enum, and Function Definitions

### 2.1 `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

**Design Notes:**
- `FeeTier` inherits from `enum.StrEnum` so tier values serialize directly as canonical lowercase strings.
- `SplitAllocation` uses `ConfigDict(extra="forbid", frozen=True)` to reject unexpected JSON/keyword fields (satisfying REQ-2 and Article IV) and guarantee immutability of settled allocation records.
- All monetary fields are typed strictly as `int` or `tuple[int, ...]` — `float` is never used.

### 2.2 `src/bps_split/allocator.py`

```python
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType({
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
})


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

**Design Notes:**
- `TIER_BPS` is an immutable `MappingProxyType` lookup table mapping each `FeeTier` member to its integer basis points, avoiding `if/elif` chains (REQ-1, Article VI) and preventing accidental runtime mutation.

### 2.3 `src/bps_split/__init__.py`

```python
from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = [
    "FeeTier",
    "SplitAllocation",
    "allocate_payout",
]
```

---

## 3. Algorithms & Invariants

### 3.1 `allocate_payout(gross_cents, tier, weights)`

The allocation executes in $O(n)$ time and $O(n)$ auxiliary space where $n = \text{len}(\text{weights})$, using Python's arbitrary-precision `int` arithmetic exclusively:

1. **Input Validation (Fail-Fast)**
   - Reject `gross_cents` if `isinstance(gross_cents, bool)` or `not isinstance(gross_cents, int)` or `gross_cents < 0`.
   - Resolve `tier_bps = TIER_BPS.get(tier)`; reject if `tier_bps is None`.
   - Reject `weights` if `len(weights) == 0`.
   - Reject if any element `w` in `weights` satisfies `isinstance(w, bool)` or `not isinstance(w, int)` or `w <= 0`.

2. **Basis-Point Fee & Net Calculation**
   - Compute exact integer floor division:
     $$\text{fee\_cents} = \left\lfloor \frac{\text{gross\_cents} \times \text{tier\_bps}}{10\,000} \right\rfloor = (\text{gross\_cents} \times \text{tier\_bps}) \mathbin{//} 10\,000$$
   - Compute net payout:
     $$\text{net\_cents} = \text{gross\_cents} - \text{fee\_cents}$$
   - Because $0 \le \text{tier\_bps} \le 35 < 10\,000$ and $\text{gross\_cents} \ge 0$, it follows that $0 \le \text{fee\_cents} \le \text{gross\_cents}$ and $\text{net\_cents} \ge 0$.

3. **Weighted Pro-Rata Base Shares**
   - Compute $W = \sum_{i=0}^{n-1} \text{weights}[i]$. Since $n \ge 1$ and every $\text{weights}[i] \ge 1$, $W \ge n \ge 1$ (division by zero is impossible).
   - For each recipient index $i \in \{0, \dots, n - 1\}$:
     $$\text{base}_i = (\text{net\_cents} \times \text{weights}[i]) \mathbin{//} W$$

4. **Deterministic Remainder Distribution**
   - Compute the unallocated remainder:
     $$\text{rem} = \text{net\_cents} - \sum_{i=0}^{n-1} \text{base}_i$$
   - **Bounds Proof:** Let $r_i = (\text{net\_cents} \times \text{weights}[i]) \bmod W$. Then $0 \le r_i \le W - 1$ and
     $$\text{rem} = \frac{\sum_{i=0}^{n-1} r_i}{W} \le \frac{n(W - 1)}{W} < n.$$
     Since $\text{rem}$ is a non-negative integer strictly less than $n$, $0 \le \text{rem} \le n - 1$ always holds.
   - Assign `+1` cent to each leading index $i < \text{rem}$:
     $$\text{shares\_cents}[i] = \text{base}_i + (1 \text{ if } i < \text{rem} \text{ else } 0)$$

5. **Result Construction**
   - Return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

### 3.2 Guaranteed Post-Conditions (Invariants)

For every valid call to `allocate_payout`:
- `fee_cents >= 0`, `net_cents >= 0`, and every `s >= 0` for `s in shares_cents`.
- `len(shares_cents) == len(weights)`.
- `sum(shares_cents) == net_cents`.
- `fee_cents + sum(shares_cents) == gross_cents` (strict cent conservation, including for arbitrarily large integers such as $10^{18} + 7$).

---

## 4. Error-Handling Behavior

All invalid inputs fail fast with explicit, descriptive exceptions; errors are never silently caught or coerced.

| Failure Condition | Exception Type | Trigger Location | Descriptive Message Pattern |
| :--- | :--- | :--- | :--- |
| `gross_cents < 0` or non-integer/bool | `ValueError` | `allocate_payout` | `"gross_cents must be a non-negative integer, got ..."` |
| Unknown or invalid `tier` not in `TIER_BPS` | `ValueError` | `allocate_payout` | `"Unsupported fee tier: ..."` |
| Empty `weights` (`len(weights) == 0`) | `ValueError` | `allocate_payout` | `"weights must not be empty"` |
| Any weight `w <= 0` or non-integer/bool | `ValueError` | `allocate_payout` | `"All weights must be positive integers, got ... at index ..."` |
| Unexpected/extra field passed to `SplitAllocation` | `pydantic.ValidationError` | `SplitAllocation` | Pydantic `extra_forbidden` error |
| Wrong field type passed to `SplitAllocation` | `pydantic.ValidationError` | `SplitAllocation` | Pydantic type validation error |

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

Unit tests executed via `pytest` will cover:
1. **Retail tier & remainder distribution:** `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3_322, 3_322, 3_321)`.
2. **Parametrized tier coverage:** All five `FeeTier` members (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) with `gross_cents=123_456` and `weights=(1,)`, asserting exact floor-division fees `(432, 246, 123, 37, 0)`.
3. **Unequal weights with leading remainder:** `allocate_payout(100, FeeTier.INTERNAL, (1, 2, 4))` -> `shares_cents=(15, 28, 57)`.
4. **Zero gross payout:** `allocate_payout(0, FeeTier.PLUS, (3, 7))` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
5. **Large integer precision:** `gross_cents = 10**18 + 7`, `tier = FeeTier.SOVEREIGN`, `weights = (1, 2, 3, 4, 5)` -> exact conservation with zero float precision loss.
6. **Validation failures:** Negative `gross_cents`, empty `weights`, zero weight `(2, 0, 3)`, negative weight `(2, -1, 3)`, boolean inputs, and invalid `tier` each raising `ValueError`.
7. **Contract strictness:** Passing unexpected keyword/JSON fields to `SplitAllocation` raises `pydantic.ValidationError`.
