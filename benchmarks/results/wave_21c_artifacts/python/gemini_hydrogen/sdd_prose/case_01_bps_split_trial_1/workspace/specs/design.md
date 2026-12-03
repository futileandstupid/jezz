# Design Document: `bps_split`

## 1. Architecture Overview

The `bps_split` package implements deterministic, exact integer-arithmetic basis-point (bps) fee calculation and pro-rata cent allocation. It is structured into a contracts layer (`contracts.py`), an allocation engine (`allocator.py`), and a package root (`__init__.py`) that exposes the public API.

All monetary calculations use Python `int` arithmetic exclusively (`*`, `//`, `+`, `-`). Floating-point types (`float`) are never used, guaranteeing exact cent conservation (`fee_cents + sum(shares_cents) == gross_cents`).

### Package Layout
- `src/bps_split/__init__.py` — Public API re-exports (`FeeTier`, `SplitAllocation`, `allocate_payout`).
- `src/bps_split/contracts.py` — Domain enums and Pydantic data models.
- `src/bps_split/allocator.py` — Lookup table for basis-point rates and `allocate_payout` implementation.
- `tests/test_bps_split.py` — `pytest` unit test suite.

---

## 2. Module Specifications & Public Contracts

### 2.1 `src/bps_split/contracts.py`

Defines the fee tier enumeration and the immutable/validated output model using Python 3.14 type annotations, `enum.StrEnum`, and `pydantic.BaseModel`.

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"       # 35 bps
    PLUS = "plus"           # 20 bps
    PRIME = "prime"         # 10 bps
    SOVEREIGN = "sovereign" # 3 bps
    INTERNAL = "internal"   # 0 bps


class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

- **`FeeTier`**: `StrEnum` representing supported fee tiers.
- **`SplitAllocation`**: `BaseModel` with `extra="forbid"` to reject unexpected fields, holding:
  - `fee_cents: int` — Fee deducted in cents.
  - `net_cents: int` — Remaining amount after fee (`gross_cents - fee_cents`).
  - `shares_cents: tuple[int, ...]` — Pro-rata cent shares matching the order and length of `weights`.

### 2.2 `src/bps_split/allocator.py`

Defines the tier-to-bps lookup table and the core `allocate_payout` function.

```python
from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: int = 10_000

FEE_TIER_BPS: dict[FeeTier, int] = {
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
}


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

- **`FEE_TIER_BPS`**: Constant lookup dictionary mapping each `FeeTier` member to its integer basis-point rate (`35`, `20`, `10`, `3`, `0`), avoiding `if/elif` chains.
- **`allocate_payout`**: Validates inputs, computes exact integer fee and net amounts, performs pro-rata allocation with deterministic remainder distribution, and returns a `SplitAllocation`.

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

## 3. Algorithms & Mathematical Invariants

### 3.1 Input Validation
Before performing any arithmetic, `allocate_payout` validates:
1. **`gross_cents >= 0`**: If `gross_cents < 0`, raise `ValueError("gross_cents must be non-negative")`.
2. **`weights` non-empty**: If `len(weights) == 0`, raise `ValueError("weights must not be empty")`.
3. **Positive weights**: If any `w <= 0` in `weights`, raise `ValueError("all weights must be positive integers")`.
4. **Valid `tier`**: Resolve `tier_bps = FEE_TIER_BPS.get(tier)`. If `tier_bps is None` (e.g., an unrecognized value), raise `ValueError(f"Unsupported fee tier: {tier!r}")`. (Note: `FeeTier(tier)` coercion is not relied upon silently; explicit lookup ensures descriptive `ValueError`.)

### 3.2 Exact Fee & Net Computation
Using exact integer floor division:
```python
fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
net_cents = gross_cents - fee_cents
```
Since `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, it holds that `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

### 3.3 Pro-Rata Base & Remainder Distribution
Let $n = \text{len}(\text{weights})$ and $W = \sum_{i=0}^{n-1} \text{weights}[i] > 0$:
1. Compute integer base shares:
   ```python
   total_weight = sum(weights)
   base_shares = [(net_cents * w) // total_weight for w in weights]
   ```
2. Compute remainder cents:
   ```python
   remainder = net_cents - sum(base_shares)
   ```
   Because each floor division loses strictly less than $1$ cent per weight term (specifically, $\frac{(net\_cents \cdot w_i) \bmod W}{W} < 1$), summing over $n$ terms yields $0 \le \text{remainder} < n$.
3. Distribute remainder deterministically to the earliest indices `0 .. remainder - 1`:
   ```python
   shares = tuple(
       base + (1 if idx < remainder else 0)
       for idx, base in enumerate(base_shares)
   )
   ```
4. Return:
   ```python
   return SplitAllocation(
       fee_cents=fee_cents,
       net_cents=net_cents,
       shares_cents=shares,
   )
   ```

### 3.4 Conservation Invariants
For all valid inputs:
- `len(shares_cents) == len(weights)`
- `sum(shares_cents) == sum(base_shares) + remainder == net_cents`
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`
- All loops are bounded by `len(weights)` with $O(n)$ time and space complexity.

---

## 4. Error Handling

| Condition | Exception | Message / Behavior |
|---|---|---|
| `gross_cents < 0` | `ValueError` | Descriptive message indicating `gross_cents` cannot be negative. |
| `weights == ()` | `ValueError` | Descriptive message indicating `weights` must be non-empty. |
| Any `w <= 0` in `weights` | `ValueError` | Descriptive message indicating all weights must be positive. |
| Unknown `tier` not in `FEE_TIER_BPS` | `ValueError` | Descriptive message identifying the unsupported tier. |
| Unexpected extra fields on `SplitAllocation` | `pydantic.ValidationError` | Rejected via `ConfigDict(extra="forbid")`. |

No exceptions are silently caught or suppressed.

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

Unit tests using `pytest` will cover:
1. **Fee Tier Mapping**: Verify all 5 `FeeTier` values (`RETAIL`: 35, `PLUS`: 20, `PRIME`: 10, `SOVEREIGN`: 3, `INTERNAL`: 0).
2. **Acceptance Scenarios**:
   - `gross_cents=10000`, `FeeTier.RETAIL`, `weights=(1, 1, 1)` -> `fee_cents=35`, `net_cents=9965`, `shares_cents=(3322, 3322, 3321)`.
   - `gross_cents=1000`, `FeeTier.INTERNAL`, `weights=(2, 3)` -> `fee_cents=0`, `net_cents=1000`, `shares_cents=(400, 600)`.
   - `gross_cents=0`, `FeeTier.PRIME`, `weights=(1, 2)` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
3. **Conservation & Large/Odd Values**: Parametrized tests across varied `gross_cents`, tiers, and weight tuples verifying `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`.
4. **Validation & Error Paths**:
   - Negative `gross_cents` (`-1`) raises `ValueError`.
   - Empty `weights` (`()`) raises `ValueError`.
   - Zero or negative weights (`(2, 0)`, `(2, -1)`, `(0,)`) raise `ValueError`.
   - `SplitAllocation` rejects extra fields.