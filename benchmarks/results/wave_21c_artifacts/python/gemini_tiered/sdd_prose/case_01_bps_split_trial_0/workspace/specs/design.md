# Design Document: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Architecture Overview

The `bps_split` package implements deterministic, exact-integer basis-point fee deduction and weighted pro-rata cent allocation for Python 3.14. The design separates immutable domain contracts from pure allocation logic so that financial calculations remain cohesive, side-effect-free, and strictly free of floating-point arithmetic.

### Module Layout & Responsibilities

| File | Responsibility |
| --- | --- |
| `src/bps_split/__init__.py` | Package entry point re-exporting public symbols (`FeeTier`, `SplitAllocation`, `allocate_payout`). |
| `src/bps_split/contracts.py` | Domain data contracts: `FeeTier(StrEnum)` and strict immutable `SplitAllocation(BaseModel)`. |
| `src/bps_split/allocator.py` | Immutable fee basis-point lookup table (`TIER_BPS`) and exact-integer `allocate_payout` algorithm. |
| `tests/test_bps_split.py` | `pytest` unit test suite verifying all fee tiers, remainder distribution, invariants, and error paths. |

### Dependency Direction

```text
tests/test_bps_split.py
        │
        ▼
src/bps_split/allocator.py ──▶ src/bps_split/contracts.py
```

`contracts.py` has no internal package dependencies (only standard library `enum` and `pydantic`). `allocator.py` imports `FeeTier` and `SplitAllocation` from `bps_split.contracts`.

---

## 2. Public Types, Enums, Constants & Function Signatures

Target runtime: **Python 3.14**.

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

**Design rationale:**
- `FeeTier(StrEnum)` guarantees type-safe enumeration members with canonical lowercase string values (REQ-001).
- `SplitAllocation(BaseModel)` uses `ConfigDict(extra="forbid", frozen=True)` so unexpected or malformed fields raise `pydantic.ValidationError` (REQ-003), and instances are immutable after construction.
- `shares_cents: tuple[int, ...]` preserves recipient ordering and prevents accidental in-place mutation of cent allocations (REQ-002).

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

**Design rationale:**
- `TIER_BPS` is a read-only `MappingProxyType[FeeTier, int]` lookup table, avoiding `if/elif` chains (Article VI, REQ-008) and preventing runtime tampering with the fee schedule.
- `BPS_DENOMINATOR = 10_000` is an integer constant representing 100% in basis points (100 bps = 1%).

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

## 3. Core Algorithm & Mathematical Invariants

### 3.1 Step-by-Step Allocation Algorithm (`allocate_payout`)

1. **Validate inputs** (see Section 4 for exact checks and `ValueError` conditions):
   - Reject `gross_cents < 0`.
   - Resolve `tier_bps = TIER_BPS.get(tier)`; reject `None`.
   - Reject empty `weights` (`len(weights) == 0`).
   - Reject any weight `w <= 0`.
2. **Compute exact fee and net payout (REQ-009):**
   ```python
   fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
   net_cents = gross_cents - fee_cents
   ```
   All operands are arbitrary-precision Python `int`; floor integer division (`//`) truncates fractional cents deterministically with zero floating-point operations.
3. **Compute pro-rata base shares and remainder (REQ-010):**
   ```python
   total_weight = sum(weights)
   base_shares = tuple((net_cents * w) // total_weight for w in weights)
   rem = net_cents - sum(base_shares)
   ```
4. **Distribute indivisible remainder cents deterministically (REQ-011):**
   ```python
   shares_cents = tuple(
       base + (1 if idx < rem else 0)
       for idx, base in enumerate(base_shares)
   )
   ```
5. **Return immutable result:**
   ```python
   return SplitAllocation(
       fee_cents=fee_cents,
       net_cents=net_cents,
       shares_cents=shares_cents,
   )
   ```

### 3.2 Conservation & Bounds Proof (REQ-012)

Let $n = \text{len}(weights) \ge 1$, $W = \sum_{i=0}^{n-1} w_i \ge n > 0$, and $N = net\_cents \ge 0$.

- Because $0 \le tier\_bps \le 35 < 10{,}000$, we have $0 \le fee\_cents \le gross\_cents$ and $net\_cents = gross\_cents - fee\_cents \ge 0$.
- For each index $i$, let $q_i = \lfloor (N \cdot w_i) / W \rfloor$. By definition of floor division:
  $$\frac{N \cdot w_i}{W} - 1 < q_i \le \frac{N \cdot w_i}{W}$$
- Summing across all $n$ recipients:
  $$N - n < \sum_{i=0}^{n-1} q_i \le N \implies 0 \le rem = N - \sum_{i=0}^{n-1} q_i < n$$
- Since $0 \le rem < n$, adding $+1$ to indices $0, \dots, rem - 1$ always stays strictly within bounds `[0, n - 1]` and adds exactly `rem` cents total.
- Therefore:
  - `sum(shares_cents) == sum(base_shares) + rem == net_cents`
  - `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`
  - `len(shares_cents) == len(weights)`

### 3.3 Complexity & Bounded Execution

- **Time complexity:** $O(n)$ where $n = \text{len}(weights)$ (single pass for validation, single pass for base shares, single pass for remainder distribution).
- **Space complexity:** $O(n)$ for the output tuple of length $n$.
- No recursion or unbounded loops.

---

## 4. Error-Handling Behavior

All invalid inputs fail fast with descriptive `ValueError` exceptions (Article V); no exceptions are swallowed.

| Condition | Requirement | Behavior |
| --- | --- | --- |
| `gross_cents < 0` | REQ-004 | Raise `ValueError(f"gross_cents must be non-negative, got {gross_cents}")`. |
| `tier not in TIER_BPS` | REQ-007 | Raise `ValueError(f"Unsupported fee tier: {tier!r}")`. |
| `len(weights) == 0` | REQ-005 | Raise `ValueError("weights must not be empty")`. |
| Any `w <= 0` in `weights` | REQ-006 | Raise `ValueError(f"All weights must be positive integers, got {weights!r}")`. |
| Unexpected/malformed fields in `SplitAllocation` | REQ-003 | `pydantic.ValidationError` raised automatically via `ConfigDict(extra="forbid")`. |
| Mutating fields on `SplitAllocation` | Data integrity | `pydantic.ValidationError` raised automatically via `ConfigDict(frozen=True)`. |

**Validation order:**
1. `gross_cents < 0`
2. `tier not in TIER_BPS`
3. `len(weights) == 0`
4. `any(w <= 0 for w in weights)`

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

Unit tests in `tests/test_bps_split.py` (REQ-013) will verify:

1. **Contract & Model Validation (REQ-001, REQ-002, REQ-003):**
   - Exact `FeeTier` member names and string values.
   - `SplitAllocation` rejects unexpected fields via `SplitAllocation.model_validate(...)` (`pytest.raises(ValidationError)`).
   - `SplitAllocation` immutability (`frozen=True`).
2. **Fee Tier Coverage (REQ-008, REQ-009):**
   - Parametrized tests across all five tiers (`RETAIL=35`, `PLUS=20`, `PRIME=10`, `SOVEREIGN=3`, `INTERNAL=0`).
   - Floor truncation behavior (e.g., `gross_cents = 1_234`, `PLUS` -> `fee_cents = 2`).
3. **Pro-Rata Splits & Remainder Distribution (REQ-010, REQ-011, REQ-012):**
   - All acceptance scenarios from `spec.md` (`100_000` Retail `(1, 1)`, `10_000` Internal `(1, 1, 1)`, `10_000` Prime `(1, 2, 3)`, `10_003` Sovereign `(1, 1, 2)`, `1_234` Plus `(1, 1, 1)`).
   - Single-recipient split `(1,)` receives full `net_cents`.
   - Zero gross payout (`gross_cents = 0`) yields `fee_cents == 0`, `net_cents == 0`, and all-zero shares.
   - Large arbitrary-precision integer gross amounts (e.g., `10**18 + 7`) verifying exact conservation without float rounding drift.
   - Invariant checks on every valid test case: `fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)`.
4. **Error Paths (REQ-004, REQ-005, REQ-006, REQ-007):**
   - Negative `gross_cents` (`-1`, `-100`) raises `ValueError`.
   - Empty `weights` (`()`) raises `ValueError`.
   - Zero or negative weight (`(2, 0, 3)`, `(2, -1)`, `(0,)`) raises `ValueError`.
   - Unrecognized `tier` (e.g., `"gold"`) raises `ValueError`.
