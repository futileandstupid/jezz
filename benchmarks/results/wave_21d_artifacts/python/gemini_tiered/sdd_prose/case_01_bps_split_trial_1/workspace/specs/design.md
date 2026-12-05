# Design Document: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Architecture & Package Layout

The `bps_split` package is structured as a minimal, cohesive Python 3.14 library with strict separation between typed domain contracts and exact-integer allocation logic.

```text
src/
└── bps_split/
    ├── __init__.py      # Public package re-exports (FeeTier, SplitAllocation, allocate_payout)
    ├── contracts.py     # Domain StrEnum and Pydantic BaseModel definitions
    └── allocator.py     # Basis-point lookup table, input validation, and allocation engine
tests/
└── test_bps_split.py    # Comprehensive pytest unit & invariant test suite
```

### Design Principles
- **Zero floating-point arithmetic:** All monetary calculations use Python's arbitrary-precision `int` with floor division (`//`) and exact remainder accounting.
- **Table-driven dispatch:** Fee rates are resolved via an immutable `Mapping[FeeTier, int]` lookup table (`TIER_BPS`) rather than `if/elif` branching.
- **Fail-fast validation:** All domain preconditions are enforced upfront with descriptive `ValueError` exceptions before any allocation occurs.
- **Strict contract serialization:** `SplitAllocation` uses `pydantic.BaseModel` with `ConfigDict(extra="forbid")` to reject unexpected JSON fields.

---

## 2. Module Specifications & Exact Public Interfaces

### 2.1 `src/bps_split/contracts.py`

Defines the public input enum and output record.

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
    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

#### Contract Notes
- `FeeTier(StrEnum)` preserves exact member names and string values required by `REQ-001`.
- `SplitAllocation(BaseModel)` preserves exact field names and types (`fee_cents: int`, `net_cents: int`, `shares_cents: tuple[int, ...]`) required by `REQ-002`.
- `ConfigDict(extra="forbid")` ensures malformed or unexpected fields in JSON deserialization are rejected.

### 2.2 `src/bps_split/allocator.py`

Defines the immutable basis-point lookup table and the `allocate_payout` entry point.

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

### 2.3 `src/bps_split/__init__.py`

Re-exports the public API surface for convenient package-level imports:

```python
from bps_split.allocator import TIER_BPS, allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = ["FeeTier", "SplitAllocation", "TIER_BPS", "allocate_payout"]
```

---

## 3. Algorithms & Mathematical Invariants

### 3.1 Step-by-Step Execution Flow

1. **Input Validation:**
   - Verify `gross_cents >= 0`; otherwise raise `ValueError`.
   - Resolve `tier_bps = TIER_BPS.get(tier)`; if `None`, raise `ValueError`.
   - Verify `len(weights) > 0`; otherwise raise `ValueError`.
   - Verify every weight `w` in `weights` satisfies `w > 0`; otherwise raise `ValueError`.

2. **Exact Basis-Point Fee Deduction (`REQ-007`):**
   ```python
   fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
   net_cents = gross_cents - fee_cents
   ```
   - Because `0 <= tier_bps <= 10_000` and `gross_cents >= 0`, we are guaranteed `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

3. **Weighted Pro-Rata Base Shares (`REQ-008`):**
   ```python
   total_weight = sum(weights)
   base_shares = [(net_cents * weight) // total_weight for weight in weights]
   ```

4. **Deterministic Remainder Distribution (`REQ-009`):**
   ```python
   remainder = net_cents - sum(base_shares)
   shares_cents = tuple(
       base + (1 if idx < remainder else 0)
       for idx, base in enumerate(base_shares)
   )
   ```

5. **Result Construction (`REQ-010`):**
   ```python
   return SplitAllocation(
       fee_cents=fee_cents,
       net_cents=net_cents,
       shares_cents=shares_cents,
   )
   ```

### 3.2 Proof of Cent Conservation & Remainder Bound

Let $n = \text{len}(\text{weights}) \ge 1$, $W = \sum_{i=0}^{n-1} w_i > 0$, and $N = \text{net\_cents} \ge 0$.

For each index $i \in \{0, \dots, n - 1\}$:
$$b_i = \left\lfloor \frac{N \cdot w_i}{W} \right\rfloor \implies \frac{N \cdot w_i}{W} - 1 < b_i \le \frac{N \cdot w_i}{W}$$

Summing across all $n$ recipients:
$$N - n < \sum_{i=0}^{n-1} b_i \le N$$

Therefore the remainder $r = N - \sum_{i=0}^{n-1} b_i$ strictly satisfies:
$$0 \le r < n$$

Adding $+1$ cent to each index $i \in \{0, \dots, r - 1\}$ distributes exactly $r$ cents across valid indices without out-of-bounds access, guaranteeing:
- $\sum_{i=0}^{n-1} \text{shares\_cents}[i] = \sum_{i=0}^{n-1} b_i + r = N = \text{net\_cents}$
- $\text{fee\_cents} + \text{net\_cents} = \text{gross\_cents}$
- $\text{fee\_cents} + \sum_{i=0}^{n-1} \text{shares\_cents}[i] = \text{gross\_cents}$
- $\text{len}(\text{shares\_cents}) = \text{len}(\text{weights})$

### 3.3 Complexity & Bounded Execution

- **Time complexity:** $O(n)$ where $n = \text{len}(\text{weights})$, using three bounded linear passes (validation/summation, base share computation, remainder adjustment).
- **Space complexity:** $O(n)$ for the base share list and final `shares_cents` tuple.
- **Integer overflow safety:** Python `int` has arbitrary precision, so arbitrarily large `gross_cents` and `weights` remain exact without overflow.

---

## 4. Error-Handling & Input Validation Contract

| Condition | Requirement | Exception | Message Guidance |
| :--- | :--- | :--- | :--- |
| `gross_cents < 0` | `REQ-004` | `ValueError` | `"gross_cents must be non-negative, got {gross_cents}"` |
| `tier not in TIER_BPS` | `REQ-003` | `ValueError` | `"Unsupported fee tier: {tier!r}"` |
| `len(weights) == 0` | `REQ-005` | `ValueError` | `"weights must contain at least one positive integer"` |
| Any `w <= 0` in `weights` | `REQ-006` | `ValueError` | `"All weights must be positive integers; got {w} at index {idx}"` |
| Unexpected fields in `SplitAllocation` | Art. IV | `pydantic.ValidationError` | Raised automatically by `ConfigDict(extra="forbid")` |

No exceptions are swallowed anywhere in the package.

---

## 5. Verification & Testing Plan (`tests/test_bps_split.py`)

Unit tests in `tests/test_bps_split.py` will validate every requirement (`REQ-001` through `REQ-011`) and acceptance scenario:

1. **Contract & Enum Tests (`REQ-001`, `REQ-002`, `REQ-003`):**
   - Verify exact `FeeTier` member names, string values, and `TIER_BPS` rates (`35`, `20`, `10`, `3`, `0`).
   - Verify `SplitAllocation` field types, JSON serialization/deserialization, and rejection of extra fields.
2. **Acceptance Scenario Tests (`REQ-007`–`REQ-010`):**
   - Retail tier even split: `(100_000, FeeTier.RETAIL, (1, 1))` -> `fee=350`, `net=99_650`, `shares=(49_825, 49_825)`.
   - Remainder `1`: `(100, FeeTier.INTERNAL, (1, 1, 1))` -> `shares=(34, 33, 33)`.
   - Remainder `2`: `(101, FeeTier.INTERNAL, (1, 1, 1))` -> `shares=(34, 34, 33)`.
   - Unequal weights with `FeeTier.PLUS`: `(10_000, FeeTier.PLUS, (1, 2, 3))` -> `fee=20`, `net=9_980`, `shares=(1_664, 3_326, 4_990)`.
   - Floor division of fractional bps with `FeeTier.SOVEREIGN`: `(1_000, FeeTier.SOVEREIGN, (1,))` -> `fee=0`, `net=1_000`, `shares=(1_000,)`.
   - `FeeTier.PRIME` (10 bps) with non-zero gross and multi-recipient split.
3. **Edge Cases & Large Values (`REQ-010`, `REQ-011`):**
   - Zero gross payout: `(0, FeeTier.PRIME, (2, 3))` -> `fee=0`, `net=0`, `shares=(0, 0)`.
   - Single-recipient allocation across all tiers.
   - Very large integer amounts (e.g., `10**18 + 7` cents) verifying exact conservation without float precision loss.
   - Parameterized conservation-of-cents invariant assertions across combinations of amounts, tiers, and weight tuples.
4. **Validation & Rejection Tests (`REQ-004`, `REQ-005`, `REQ-006`):**
   - `gross_cents = -1` raises `ValueError`.
   - `weights = ()` raises `ValueError`.
   - `weights = (2, 0, 1)` raises `ValueError`.
   - `weights = (2, -5, 1)` raises `ValueError`.
   - Invalid/unsupported `tier` raises `ValueError`.

---

## 6. Constitutional Compliance Checklist

- **Article I (Specification Primacy):** Exact paths (`src/bps_split/contracts.py`, `src/bps_split/allocator.py`, `tests/test_bps_split.py`), names (`FeeTier`, `SplitAllocation`, `allocate_payout`), fields, and signatures preserved verbatim.
- **Article II (Type Safety):** Targets Python 3.14 with explicit type annotations, `StrEnum`, and `pydantic.BaseModel`.
- **Article III (Exact Arithmetic):** Exclusively integer arithmetic (`*`, `//`, `+`, `-`); zero `float` usage.
- **Article IV (Input Containment):** Strict input validation and `ConfigDict(extra="forbid")` on `SplitAllocation`.
- **Article V (Fault Handling & Bounded Execution):** Explicit `ValueError` exceptions with descriptive messages; bounded $O(n)$ loops.
- **Article VI (Cohesion & Clean Control Flow):** Focused modules and `TIER_BPS` lookup table instead of `if/elif` chains.
- **Article VII (Verification):** Full `pytest` coverage planned in `tests/test_bps_split.py`.
