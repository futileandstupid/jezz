# Design Document: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Architecture & Module Layout

The `bps_split` package is structured as a small, cohesive Python 3.14 library with strict separation between immutable data contracts and pure integer allocation logic.

### Package Tree

```
src/
  bps_split/
    __init__.py      # Public package re-exports (FeeTier, SplitAllocation, allocate_payout)
    contracts.py     # Domain StrEnum and strict Pydantic v2 models
    allocator.py     # Basis-point lookup table and exact-integer allocation algorithm
tests/
  test_bps_split.py  # pytest unit tests covering REQ-01 through REQ-10 and edge cases
```

### Module Responsibilities & Dependency Graph

- **`bps_split.contracts`** (no internal dependencies):
  - Defines `FeeTier` (`enum.StrEnum`) and `SplitAllocation` (`pydantic.BaseModel`).
  - Owns data representation, immutability (`frozen=True`), and strict schema validation (`extra="forbid"`).
- **`bps_split.allocator`** (depends only on `bps_split.contracts`):
  - Defines the read-only basis-point schedule `TIER_BPS` and denominator constant `BPS_DENOMINATOR = 10_000`.
  - Implements `allocate_payout`, encapsulating input validation, exact integer fee deduction, and deterministic pro-rata remainder distribution.
- **`bps_split.__init__`** (re-export facade):
  - Re-exports `FeeTier`, `SplitAllocation`, and `allocate_payout` via `__all__` for ergonomic imports while preserving canonical module paths.

```text
__init__.py ──► allocator.py ──► contracts.py
      └──────────────────────────▲
```

---

## 2. Exact Public Definitions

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

#### Contract Notes
- `FeeTier` inherits from `enum.StrEnum` so members serialize cleanly as lowercase strings (`"retail"`, `"plus"`, `"prime"`, `"sovereign"`, `"internal"`) and compare equal to their string values.
- `SplitAllocation` uses `ConfigDict(extra="forbid", frozen=True)` to reject unexpected fields during `model_validate` / instantiation (REQ-09) and guarantee immutability of returned allocations.
- `shares_cents` is typed as `tuple[int, ...]` to preserve recipient order and prevent post-construction mutation.

### 2.2 `src/bps_split/allocator.py`

```python
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

#### Lookup Table Design (REQ-01, Article VI)
- `TIER_BPS` is wrapped in `MappingProxyType` so the schedule cannot be mutated at runtime.
- Lookup is $O(1)$ dictionary access rather than an `if/elif` chain.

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

All monetary calculations use Python's arbitrary-precision `int` arithmetic (`*`, `//`, `+`, `-`). Floating-point types (`float`), true division (`/`), and `Decimal` conversions are strictly forbidden (Article III).

### 3.1 Step-by-Step Allocation Algorithm (`allocate_payout`)

1. **Validate Inputs** (fail fast before any arithmetic):
   - If `gross_cents < 0`, raise `ValueError("gross_cents must be non-negative")`.
   - If `len(weights) == 0`, raise `ValueError("weights must be non-empty")`.
   - If any `w <= 0` in `weights`, raise `ValueError("all weights must be positive integers")`.
   - Resolve `tier_bps = TIER_BPS.get(tier)`. If `tier_bps is None`, raise `ValueError(f"unsupported fee tier: {tier!r}")`.

2. **Compute Fee & Net Payout (REQ-05)**:
   ```python
   fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
   net_cents = gross_cents - fee_cents
   ```
   - Floor integer division truncates fractional cents downward toward zero (since `gross_cents >= 0` and `tier_bps >= 0`).
   - Because `0 <= tier_bps <= 35 < 10_000`, it always holds that `0 <= fee_cents <= gross_cents` and `net_cents >= 0`.
   - When `gross_cents == 0` (REQ-08), `fee_cents == 0` and `net_cents == 0`.

3. **Compute Pro-Rata Base Shares (REQ-06)**:
   ```python
   total_weight = sum(weights)
   base_shares = [(net_cents * weight) // total_weight for weight in weights]
   ```
   - `total_weight >= len(weights) >= 1`, so division by zero is impossible.
   - When `gross_cents == 0`, `base_shares` is `[0] * len(weights)`.

4. **Distribute Remainder Deterministically (REQ-07)**:
   ```python
   remainder = net_cents - sum(base_shares)
   shares_cents = tuple(
       base + (1 if idx < remainder else 0)
       for idx, base in enumerate(base_shares)
   )
   ```

5. **Return Immutable Result**:
   ```python
   return SplitAllocation(
       fee_cents=fee_cents,
       net_cents=net_cents,
       shares_cents=shares_cents,
   )
   ```

### 3.2 Proof of Exact Cent Conservation & Bounds (REQ-10)

Let $n = \text{len}(\text{weights}) \ge 1$, $w_i \ge 1$ for $0 \le i < n$, $W = \sum_{i=0}^{n-1} w_i$, and $N = \text{net\_cents} \ge 0$.

By Euclidean division, for each recipient $i$:
$$N \cdot w_i = b_i \cdot W + r_i, \quad b_i = \lfloor (N \cdot w_i) / W \rfloor \ge 0, \quad 0 \le r_i \le W - 1.$$

Summing over all $i \in \{0, \dots, n-1\}$:
$$N \cdot W = \left(\sum_{i=0}^{n-1} b_i\right) W + \sum_{i=0}^{n-1} r_i \implies \text{rem} = N - \sum_{i=0}^{n-1} b_i = \frac{\sum_{i=0}^{n-1} r_i}{W}.$$

Since $0 \le r_i \le W - 1$ for each $i$:
$$0 \le \sum_{i=0}^{n-1} r_i \le n(W - 1) < nW \implies 0 \le \text{rem} < n.$$

Therefore:
- `remainder` is always an integer in `[0, len(weights) - 1]`.
- Exactly `remainder` recipients (indices `0 .. remainder - 1`) receive `+1` cent.
- `sum(shares_cents) == sum(base_shares) + remainder == net_cents`.
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`.
- Every share satisfies `shares_cents[i] >= 0`.

### 3.3 Complexity Analysis

- **Time Complexity**: $O(n)$ where $n = \text{len}(\text{weights})$ (single-pass validation, sum, base share list comprehension, remainder sum, and final tuple construction).
- **Space Complexity**: $O(n)$ for the intermediate `base_shares` list and returned `shares_cents` tuple.
- **Bounded Execution**: All loops iterate strictly over the finite input tuple `weights`; no recursion or unbounded iteration exists (Article V).

---

## 4. Error-Handling & Validation Specification

| Condition | Requirement | Exception Raised | Error Behavior |
| --- | --- | --- | --- |
| `gross_cents < 0` | REQ-02 | `ValueError` | Descriptive message noting `gross_cents` must be `>= 0`. |
| `len(weights) == 0` | REQ-03 | `ValueError` | Descriptive message noting `weights` must not be empty. |
| Any `w <= 0` in `weights` | REQ-04 | `ValueError` | Descriptive message noting all weights must be strictly positive (`> 0`). |
| `tier` not in `TIER_BPS` | REQ-01 / Art. V | `ValueError` | Descriptive message naming the unsupported tier (prevents leaking `KeyError`). |
| Unexpected field on `SplitAllocation` | REQ-09 | `pydantic.ValidationError` | Raised automatically by `ConfigDict(extra="forbid")`. |
| Attribute mutation on `SplitAllocation` | Contract safety | `pydantic.ValidationError` | Raised automatically by `ConfigDict(frozen=True)`. |

No broad `try/except` blocks or silent error suppression are used anywhere in the package (Article V).

---

## 5. Verification & Test Plan (`tests/test_bps_split.py`)

Unit tests authored with `pytest` will verify every requirement and acceptance scenario:

1. **Tier Fee Schedule (REQ-01, REQ-05)**:
   - Parametrized test across all five `FeeTier` members (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) verifying exact `fee_cents` (`35`, `20`, `10`, `3`, `0`) and `net_cents` for `gross_cents = 10_000`.
   - Floor truncation test (`gross_cents = 999`, `FeeTier.SOVEREIGN`, `weights = (2, 3)` -> `fee_cents == 0`, `net_cents == 999`, `shares_cents == (400, 599)`).
2. **Pro-Rata Split & Remainder Distribution (REQ-06, REQ-07)**:
   - Standard even split (`100_000`, `RETAIL`, `(1, 1)` -> `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (49_825, 49_825)`).
   - Single remainder cent (`10_000`, `INTERNAL`, `(1, 1, 1)` -> `(3334, 3333, 3333)`).
   - Multiple remainder cents (`10`, `INTERNAL`, `(1, 1, 1, 1)` -> `(3, 3, 2, 2)`).
   - Asymmetric weights with large integer amounts (e.g., `10**18` cents) confirming exact integer precision without float overflow or drift.
3. **Zero Gross Edge Case (REQ-08)**:
   - `allocate_payout(0, FeeTier.PLUS, (5, 10, 15))` returns `fee_cents == 0`, `net_cents == 0`, `shares_cents == (0, 0, 0)`.
4. **Input Validation Failures (REQ-02, REQ-03, REQ-04)**:
   - Negative `gross_cents` (`-1`, `-10_000`) raises `ValueError`.
   - Empty `weights` (`()`) raises `ValueError`.
   - Zero weight (`(2, 0, 3)`) and negative weight (`(2, -1)`) raise `ValueError`.
5. **Contract Strictness & Invariants (REQ-09, REQ-10)**:
   - `SplitAllocation.model_validate({"fee_cents": 0, "net_cents": 10, "shares_cents": (10,), "unexpected": 1})` raises `pydantic.ValidationError`.
   - Immutability check: mutating `allocation.fee_cents` raises `pydantic.ValidationError`.
   - Conservation invariant check across a matrix of `(gross_cents, tier, weights)` combinations verifying `fee_cents >= 0`, `net_cents >= 0`, `all(s >= 0 for s in shares_cents)`, `len(shares_cents) == len(weights)`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents`.
