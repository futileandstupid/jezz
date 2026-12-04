# Design: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Architecture & Module Layout

The `bps_split` package is organized into three focused modules under `src/bps_split/` plus a dedicated `pytest` test suite under `tests/`. Each module has a single cohesive responsibility targeting Python 3.14 with strict type annotations and zero floating-point arithmetic.

```
src/
└── bps_split/
    ├── __init__.py      # Public package re-exports (__all__)
    ├── contracts.py     # Domain StrEnum (FeeTier) & immutable Pydantic model (SplitAllocation)
    └── allocator.py     # Basis-point lookup table (TIER_BPS) & allocate_payout engine
tests/
└── test_bps_split.py    # pytest unit suite covering tiers, splits, invariants, and errors
```

### Dependency Direction

- `contracts.py` depends only on the Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`).
- `allocator.py` depends on `contracts.py` (`FeeTier`, `SplitAllocation`) and standard library `typing.Final`.
- `__init__.py` re-exports the public symbols from `contracts.py` and `allocator.py` with no business logic.
- `tests/test_bps_split.py` imports exclusively from `bps_split` (or its public submodules) and `pytest`/`pydantic.ValidationError`.

---

## 2. Public Types, Constants & Function Definitions

### 2.1 `src/bps_split/contracts.py`

Defines the immutable domain contracts. `FeeTier` uses `enum.StrEnum` for self-documenting string values, and `SplitAllocation` uses `pydantic.BaseModel` configured with `extra="forbid"` (rejecting unknown fields) and `frozen=True` (enforcing immutability).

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
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

### 2.2 `src/bps_split/allocator.py`

Defines the basis-point denominator constant, the `TIER_BPS` lookup table (avoiding `if/elif` chains per Article VI), and the `allocate_payout` pure function.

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

### 2.3 `src/bps_split/__init__.py`

Provides the top-level package facade:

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

All monetary calculations use Python arbitrary-precision `int` operations (`*`, `//`, `+`, `-`). Floating-point types (`float`, `/`) are strictly prohibited.

### 3.1 Tiered Basis-Point Fee Calculation

1. Resolve `tier_bps = TIER_BPS[tier]` in $O(1)$ time via dictionary lookup.
2. Compute integer-floored fee:
   ```python
   fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
   ```
   Because $0 \le \text{tier\_bps} \le 35 < 10{,}000$ and $\text{gross\_cents} \ge 0$, it follows that $0 \le \text{fee\_cents} \le \text{gross\_cents}$.
3. Compute net distributable amount:
   ```python
   net_cents = gross_cents - fee_cents
   ```
   Guarantees $\text{net\_cents} \ge 0$ and $\text{fee\_cents} + \text{net\_cents} == \text{gross\_cents}$.

### 3.2 Weighted Pro-Rata Split & Deterministic Remainder Distribution

Given validated `weights` of length $n \ge 1$ where every $w_i \ge 1$:

1. Compute total weight:
   ```python
   total_weight = sum(weights)
   ```
   Since $n \ge 1$ and $w_i \ge 1$, $\text{total\_weight} \ge n \ge 1$ (division by zero is impossible).
2. Compute floored base share per recipient:
   ```python
   base_shares = tuple((net_cents * w) // total_weight for w in weights)
   ```
3. Compute exact remainder:
   ```python
   rem = net_cents - sum(base_shares)
   ```
4. Distribute `+1` cent to each index $i \in [0, \text{rem} - 1]$:
   ```python
   shares_cents = tuple(
       base + (1 if idx < rem else 0)
       for idx, base in enumerate(base_shares)
   )
   ```
5. Return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

### 3.3 Proof of Conservation & Bounds

For each recipient $i \in \{0, \dots, n - 1\}$:

$$\frac{\text{net\_cents} \cdot w_i}{W} - 1 < \left\lfloor \frac{\text{net\_cents} \cdot w_i}{W} \right\rfloor \le \frac{\text{net\_cents} \cdot w_i}{W}$$

Summing over all $n$ recipients (with $W = \sum_{i=0}^{n-1} w_i$):

$$\text{net\_cents} - n < \sum_{i=0}^{n-1} \text{base}_i \le \text{net\_cents} \implies 0 \le \text{rem} < n$$

Therefore:
- Every index $0 \le i < \text{rem}$ exists within `range(len(weights))`.
- Exactly `rem` recipients receive `+1` cent, so `sum(shares_cents) == sum(base_shares) + rem == net_cents`.
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`.
- `len(shares_cents) == len(weights)`.

### 3.4 Complexity & Bounded Execution

- **Time Complexity:** $O(n)$ where $n = \text{len}(\text{weights})$, consisting of bounded linear passes over `weights` and `base_shares`.
- **Space Complexity:** $O(n)$ for the base and final share tuples.
- **No unbounded loops or recursion:** Execution is strictly deterministic and finite.

---

## 4. Validation & Error-Handling Behavior

Validation runs fail-fast at the entry of `allocate_payout` before any arithmetic is performed. No exceptions are swallowed.

| Condition | Check | Exception Raised |
|---|---|---|
| Negative or boolean `gross_cents` | `isinstance(gross_cents, bool) or gross_cents < 0` | `ValueError(f"gross_cents must be a non-negative integer; got {gross_cents!r}")` |
| Unsupported or non-`FeeTier` `tier` | `not isinstance(tier, FeeTier) or tier not in TIER_BPS` | `ValueError(f"Unsupported fee tier: {tier!r}")` |
| Empty `weights` | `len(weights) == 0` | `ValueError("weights must be a non-empty tuple of positive integers")` |
| Non-positive or boolean element in `weights` | `any(isinstance(w, bool) or w <= 0 for w in weights)` | `ValueError(f"all weights must be positive integers; got {weights!r}")` |
| Unexpected fields on `SplitAllocation` | Pydantic `ConfigDict(extra="forbid", frozen=True)` | `pydantic.ValidationError` |

### Design Notes on Validation

- **Boolean rejection:** In Python, `bool` is a subclass of `int` (`True == 1`, `False == 0`). Rejecting `bool` explicitly prevents accidental acceptance of `True`/`False` as cents or weights.
- **Strict `FeeTier` membership:** Checking `isinstance(tier, FeeTier)` alongside `tier not in TIER_BPS` ensures unrecognized strings or objects raise a descriptive `ValueError` rather than a `KeyError`.
- **Immutability:** `frozen=True` on `SplitAllocation` ensures returned allocations cannot be mutated by callers after verification.

---

## 5. Verification & Test Strategy (`tests/test_bps_split.py`)

The `pytest` suite will cover:

1. **Tier Rates (`@pytest.mark.parametrize`):** All five `FeeTier` members (`RETAIL` 35 bps, `PLUS` 20 bps, `PRIME` 10 bps, `SOVEREIGN` 3 bps, `INTERNAL` 0 bps) against `gross_cents = 100_000` and `weights = (1,)`.
2. **Remainder Distribution:**
   - Equal weights (`10_000`, `RETAIL`, `(1, 1, 1)` -> `fee=35`, `net=9_965`, `shares=(3_322, 3_322, 3_321)`).
   - Asymmetric weights (`100`, `INTERNAL`, `(1, 2, 4)` -> `fee=0`, `net=100`, `shares=(15, 28, 57)`).
3. **Boundary & Scale Cases:**
   - Zero payout (`gross_cents = 0`, `RETAIL`, `(3, 7)` -> `fee=0`, `net=0`, `shares=(0, 0)`).
   - Sub-threshold small payout where integer floor yields zero fee (`250`, `RETAIL`, `(1, 1)` -> `fee=0`, `net=250`, `shares=(125, 125)`).
   - Single recipient (`weights = (5,)` -> single share equals `net_cents`).
   - Large arbitrary-precision integer payout (e.g., `10**18 + 7` cents) verifying exact conservation without float precision loss.
4. **Conservation Invariant Sweep:** Parameterized combinations of `gross_cents`, `tier`, and `weights` asserting `fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)`.
5. **Error Handling:**
   - Negative `gross_cents` (`-1`, `-10_000`) -> `ValueError`.
   - Empty `weights` (`()`) -> `ValueError`.
   - Zero and negative weights (`(2, 0, 3)`, `(2, -1, 3)`, `(0,)`) -> `ValueError`.
   - Invalid/unsupported `tier` (e.g., `"unknown"`, `None`) -> `ValueError`.
   - Unexpected extra field on `SplitAllocation` (`currency="USD"`) -> `pydantic.ValidationError`.

---

## 6. Requirement Traceability

| Requirement | Design Element |
|---|---|
| REQ-1.1 | `FeeTier(StrEnum)` in `src/bps_split/contracts.py` |
| REQ-1.2 | `TIER_BPS: dict[FeeTier, int]` in `src/bps_split/allocator.py` |
| REQ-2.1, REQ-2.2 | `SplitAllocation(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)` |
| REQ-3.1–REQ-3.4 | Entry-point guards in `allocate_payout` raising `ValueError` |
| REQ-4.1, REQ-4.2 | Integer fee `(gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` |
| REQ-5.1–REQ-5.3 | Floor pro-rata `base_shares` + deterministic `+1` remainder to indices `0 .. rem - 1` |
| REQ-6.1 | `tests/test_bps_split.py` covering all tiers, splits, boundaries, and errors |
