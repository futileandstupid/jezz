# design.md
# Design: `bps_split`

## 1. Architecture Overview

`bps_split` is a Python 3.14 package structured around two cohesive modules with strict separation between domain contracts and allocation logic:

- `src/bps_split/__init__.py`: Public package facade re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout`.
- `src/bps_split/contracts.py`: Immutable data contracts (`FeeTier` enum and `SplitAllocation` Pydantic model) and the basis-point lookup mapping.
- `src/bps_split/allocator.py`: Pure, deterministic integer-arithmetic allocation engine implementing `allocate_payout`.
- `tests/test_bps_split.py`: `pytest` unit test suite verifying all acceptance scenarios, cent-conservation invariants, and error conditions.

No floating-point (`float`) arithmetic is used anywhere in the calculation pipeline.

## 2. Module & Public Interface Definitions

### 2.1 `src/bps_split/contracts.py`

Defines the fee tier enumeration, the basis-point lookup table, and the validated output model.

```python
from enum import StrEnum
from typing import Final
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported platform fee tiers."""

    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


TIER_BPS: Final[dict[FeeTier, int]] = {
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
}


class SplitAllocation(BaseModel):
    """Result of an exact integer-cent fee deduction and pro-rata split."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

Design notes:
- `TIER_BPS` maps each `FeeTier` member directly to its integer basis points, avoiding `if/elif` chains (REQ-1, Article VI).
- `SplitAllocation` uses `ConfigDict(extra="forbid", frozen=True)` so unexpected fields are rejected and allocation results are immutable once constructed (REQ-2, Article IV).

### 2.2 `src/bps_split/allocator.py`

Implements input validation, basis-point fee deduction, and deterministic pro-rata remainder distribution.

```python
from bps_split.contracts import TIER_BPS, FeeTier, SplitAllocation

_BPS_DENOMINATOR: int = 10_000


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Compute exact integer-cent fee and pro-rata recipient shares."""
```

### 2.3 `src/bps_split/__init__.py`

Re-exports the public API:

```python
from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = [
    "FeeTier",
    "SplitAllocation",
    "allocate_payout",
]
```

## 3. Algorithms & Invariants

### 3.1 Fee & Net Computation (REQ-4)

Given validated `gross_cents >= 0` and `tier_bps = TIER_BPS[tier]`:

1. `fee_cents = (gross_cents * tier_bps) // 10_000`
   - Uses exact integer floor division (`//`).
   - Since `0 <= tier_bps <= 35 < 10_000`, `0 <= fee_cents <= gross_cents`.
2. `net_cents = gross_cents - fee_cents`
   - Guarantees `fee_cents + net_cents == gross_cents`.

### 3.2 Pro-Rata Split & Remainder Distribution (REQ-5)

Given `net_cents >= 0` and `weights` of length $n \ge 1$ where every $w_i > 0$:

1. `total_weight = sum(weights)` (strictly positive integer since $n \ge 1$ and $w_i \ge 1$).
2. Compute base shares using exact integer floor division:
   `shares = [(net_cents * w) // total_weight for w in weights]`
3. Compute undistributed remainder:
   `rem = net_cents - sum(shares)`
   - Mathematical bound: For each index $i$, $\frac{\text{net} \cdot w_i}{W} - 1 < \lfloor \frac{\text{net} \cdot w_i}{W} \rfloor \le \frac{\text{net} \cdot w_i}{W}$. Summing over $i = 0 \dots n - 1$ yields $\text{net} - n < \sum \text{base}_i \le \text{net}$, so $0 \le \text{rem} < n$.
4. Distribute `+1` cent deterministically to the first `rem` indices (`0 .. rem - 1`):
   ```python
   for idx in range(rem):
       shares[idx] += 1
   ```
5. Return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=tuple(shares))`.

### 3.3 Conservation Invariant

After remainder distribution:
- `sum(shares_cents) == sum(base) + rem == net_cents`
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`

## 4. Error Handling & Validation (REQ-3, Article V)

`allocate_payout` validates all inputs before performing arithmetic and raises descriptive `ValueError` exceptions on invalid states:

| Condition | Exception | Message / Behavior |
|---|---|---|
| `gross_cents < 0` | `ValueError` | Descriptive error indicating `gross_cents` must be non-negative. |
| `len(weights) == 0` | `ValueError` | Descriptive error indicating `weights` must not be empty. |
| Any `w <= 0` in `weights` | `ValueError` | Descriptive error indicating all weights must be positive integers (`> 0`). |
| `tier` not in `TIER_BPS` | `ValueError` | `TIER_BPS.get(tier)` returns `None`; raise descriptive `ValueError` for unsupported fee tier. |

## 5. Verification Plan (`tests/test_bps_split.py`)

Unit tests using `pytest` will cover:
1. **Acceptance Scenarios**:
   - Standard fee and even split (`10_000`, `FeeTier.RETAIL`, `(1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(4_983, 4_982)`).
   - Zero gross amount (`0`, `FeeTier.PRIME`, `(2, 3)` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`).
   - Internal tier with remainder distribution (`100`, `FeeTier.INTERNAL`, `(1, 1, 1)` -> `fee_cents=0`, `net_cents=100`, `shares_cents=(34, 33, 33)`).
   - Sovereign tier (`100_000`, `FeeTier.SOVEREIGN`, `(3, 1)` -> `fee_cents=30`, `net_cents=99_970`, `shares_cents=(74_978, 24_992)`).
   - Plus tier (`FeeTier.PLUS`, 20 bps) verification.
2. **Validation & Edge Cases**:
   - `gross_cents < 0` raises `ValueError`.
   - `weights = ()` raises `ValueError`.
   - `weights` containing `0` or negative values raises `ValueError`.
   - Invalid `tier` value raises `ValueError`.
   - Unexpected fields passed to `SplitAllocation` raise `pydantic.ValidationError`.
3. **Conservation Property Check**:
   - Across varied gross amounts, tiers, and weight tuples, assert `result.fee_cents + sum(result.shares_cents) == gross_cents` and `sum(result.shares_cents) == result.net_cents`.
