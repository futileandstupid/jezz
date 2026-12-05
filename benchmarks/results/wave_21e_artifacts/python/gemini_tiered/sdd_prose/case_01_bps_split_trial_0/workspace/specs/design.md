# Design Document: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Architecture Overview

The `bps_split` package is organized into a minimal, cohesive two-module core under `src/bps_split/` with a flat public package export surface and a dedicated `pytest` suite under `tests/`.

### Module Responsibilities

| File | Responsibility |
| --- | --- |
| `src/bps_split/__init__.py` | Re-exports the public API (`FeeTier`, `SplitAllocation`, `TIER_BPS`, `allocate_payout`) via `__all__`. |
| `src/bps_split/contracts.py` | Defines immutable domain contracts (`FeeTier` `StrEnum` and `SplitAllocation` Pydantic `BaseModel`). |
| `src/bps_split/allocator.py` | Defines the basis-point lookup table (`TIER_BPS`) and the deterministic integer allocation function (`allocate_payout`). |
| `tests/test_bps_split.py` | Verifies acceptance scenarios, conservation invariants, all fee tiers, zero-gross behavior, and error conditions. |

### Dependency Direction

```text
src/bps_split/__init__.py
  ├── src/bps_split/contracts.py   (pydantic, enum.StrEnum)
  └── src/bps_split/allocator.py   (depends on contracts.py only)
```

No module performs I/O, database access, or floating-point arithmetic. All functions are pure and deterministic.

---

## 2. Exact Public Types, Constants & Function Signatures

Target runtime: **Python 3.14** with explicit PEP 484 type annotations throughout.

### 2.1 `src/bps_split/contracts.py`

```python
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

- **`FeeTier`**: Inherits from `enum.StrEnum` so members serialize cleanly as lowercase strings while providing strict enum identity.
- **`SplitAllocation`**: Uses `ConfigDict(extra="forbid", frozen=True)` to reject unexpected extra fields (raising `pydantic.ValidationError`) and prevent post-construction mutation of accounting records.

### 2.2 `src/bps_split/allocator.py`

```python
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: dict[FeeTier, int] = {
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

- **`TIER_BPS`**: Constant `dict[FeeTier, int]` lookup table mapping each `FeeTier` member to its integer basis-point rate (`0`–`35`). Replaces any `if/elif` branching (REQ-03, Article VI).
- **`BPS_DENOMINATOR`**: Constant `10_000` representing 100% in basis points (1 bps = 1 / 10,000).

### 2.3 `src/bps_split/__init__.py`

```python
from bps_split.allocator import TIER_BPS, allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = [
    "FeeTier",
    "SplitAllocation",
    "TIER_BPS",
    "allocate_payout",
]
```

---

## 3. Algorithms & Mathematical Invariants

All calculations in `allocate_payout` use Python's arbitrary-precision `int` operations (`*`, `//`, `-`, `+`, `sum`). Floating-point types (`float`, `/`) are strictly forbidden (Article III).

### 3.1 Execution Pipeline

1. **Input Validation** (fail-fast before any arithmetic):
   - Reject `gross_cents < 0` with `ValueError`.
   - Resolve `tier_bps = TIER_BPS.get(tier)`; if `tier_bps is None`, raise `ValueError`.
   - Reject `len(weights) == 0` with `ValueError`.
   - Reject any `w <= 0` in `weights` with `ValueError`.

2. **Exact Fee & Net Computation (REQ-08)**:
   ```python
   fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
   net_cents = gross_cents - fee_cents
   ```
   - Integer floor division truncates fractional cents toward zero (since `gross_cents >= 0` and `tier_bps >= 0`).
   - Since `0 <= tier_bps <= 10_000`, `0 <= fee_cents <= gross_cents`, guaranteeing `net_cents >= 0`.

3. **Pro-Rata Base Shares (REQ-09)**:
   ```python
   total_weight = sum(weights)
   base_shares = [(net_cents * weight) // total_weight for weight in weights]
   ```
   - Because every weight is strictly positive (`w >= 1`) and `len(weights) >= 1`, `total_weight >= 1`, preventing division by zero.
   - Time complexity is $O(n)$ where $n = \text{len}(\text{weights})$.

4. **Deterministic Remainder Distribution (REQ-10)**:
   ```python
   remainder = net_cents - sum(base_shares)
   shares_cents = tuple(
       base + (1 if index < remainder else 0)
       for index, base in enumerate(base_shares)
   )
   ```
   - **Bounds Proof**: For each recipient $i \in [0, n - 1]$, define $q_i = \lfloor (\text{net\_cents} \cdot w_i) / W \rfloor$ and $r_i = (\text{net\_cents} \cdot w_i) \bmod W$, where $W = \sum w_i$ and $0 \le r_i < W$. Summing over all $i$:
     $$\text{net\_cents} \cdot W = W \sum_{i=0}^{n-1} q_i + \sum_{i=0}^{n-1} r_i$$
     Therefore $\text{remainder} = \text{net\_cents} - \sum q_i = \frac{1}{W} \sum_{i=0}^{n-1} r_i$. Since $0 \le r_i < W$ for each of the $n$ terms, $0 \le \sum r_i < n \cdot W$, which strictly implies $0 \le \text{remainder} < n$.
   - Consequently, indices `0 .. remainder - 1` always exist within `0 .. n - 1`, and adding `+1` to each of the first `remainder` entries distributes the exact remainder with no overflow or leftover cents.

5. **Model Construction**:
   ```python
   return SplitAllocation(
       fee_cents=fee_cents,
       net_cents=net_cents,
       shares_cents=shares_cents,
   )
   ```

### 3.2 Invariants Guaranteed (REQ-11, REQ-12)

For all valid inputs:
- `sum(shares_cents) == sum(base_shares) + remainder == net_cents`
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`
- `len(shares_cents) == len(weights)`
- When `gross_cents == 0`: `fee_cents == 0`, `net_cents == 0`, `base_shares == [0, ..., 0]`, `remainder == 0`, and `shares_cents == (0, ..., 0)` of length `len(weights)`.

### 3.3 Complexity & Bounded Execution

- **Time Complexity**: $O(n)$ single linear passes over `weights` (validation, `sum`, base share computation, remainder adjustment). No recursion or unbounded loops.
- **Space Complexity**: $O(n)$ for the intermediate `base_shares` list and final `shares_cents` tuple.

---

## 4. Error Handling Behavior

All validation failures raise explicit, descriptive exceptions immediately without catching or swallowing errors (Article V).

| Condition | Requirement | Exception Type | Message Guidance |
| --- | --- | --- | --- |
| `gross_cents < 0` | REQ-04 | `ValueError` | `f"gross_cents must be non-negative, got {gross_cents}"` |
| `tier not in TIER_BPS` | REQ-07 | `ValueError` | `f"Unsupported fee tier: {tier!r}"` |
| `len(weights) == 0` | REQ-05 | `ValueError` | `"weights must not be empty"` |
| Any `w <= 0` in `weights` | REQ-06 | `ValueError` | `f"All weights must be positive integers, got invalid weight {w} at index {index}"` |
| Unexpected extra field in `SplitAllocation(...)` | REQ-02 | `pydantic.ValidationError` | Enforced automatically by `ConfigDict(extra="forbid")` |
| Attribute mutation on `SplitAllocation` instance | REQ-02 | `pydantic.ValidationError` | Enforced automatically by `ConfigDict(frozen=True)` |

### Validation Ordering

1. `gross_cents < 0` is checked first.
2. `tier` lookup in `TIER_BPS` is checked second (`tier_bps = TIER_BPS.get(tier)`).
3. `not weights` is checked third.
4. Element-wise `w <= 0` check runs fourth via an enumerated loop over `weights`.

---

## 5. Verification Plan (`tests/test_bps_split.py`)

The `pytest` suite will cover:

1. **Acceptance Scenarios**:
   - Retail tier (`gross_cents=100_000`, `FeeTier.RETAIL`, `weights=(1, 1, 1)`) -> `fee_cents=350`, `net_cents=99_650`, `shares_cents=(33_217, 33_217, 33_216)`.
   - Sovereign tier (`gross_cents=10_001`, `FeeTier.SOVEREIGN`, `weights=(2, 3, 5)`) -> `fee_cents=3`, `net_cents=9_998`, `shares_cents=(2_000, 2_999, 4_999)`.
   - Internal tier (`gross_cents=500`, `FeeTier.INTERNAL`, `weights=(1, 2)`) -> `fee_cents=0`, `net_cents=500`, `shares_cents=(167, 333)`.
   - Parametrized check across all 5 `FeeTier` values at `gross_cents=10_000`, `weights=(1,)` confirming exact `fee_cents` (`35`, `20`, `10`, `3`, `0`) and `net_cents` (`9_965`, `9_980`, `9_990`, `9_997`, `10_000`).
   - Zero gross (`gross_cents=0`, `FeeTier.PLUS`, `weights=(1, 4)`) -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
2. **Conservation & Remainder Invariants**:
   - Parametrized tests across varied `gross_cents` (including `0`, `1`, `7`, `999`, `10_000_000_003`) and varied weight tuples verifying `fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)`.
3. **Error Handling & Contract Integrity**:
   - `ValueError` for `gross_cents = -1`.
   - `ValueError` for `weights = ()`.
   - `ValueError` for `weights = (1, 0)` and `weights = (2, -3)`.
   - `ValueError` for an unsupported tier value (e.g., `"enterprise"` cast/passed as `tier`).
   - `pydantic.ValidationError` when instantiating `SplitAllocation` with an unexpected `extra_field` or attempting to mutate a frozen field.
