# Design Document: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Architectural Overview

`bps_split` is a pure-Python 3.14 package with a single, minimal external runtime dependency (`pydantic`). It separates domain data contracts from allocation logic across two focused modules, with a clean package-level public API and an isolated `pytest` verification suite.

### Package & Module Layout

```
src/
└── bps_split/
    ├── __init__.py       # Public API re-exports (__all__)
    ├── contracts.py      # FeeTier (StrEnum) and SplitAllocation (BaseModel)
    └── allocator.py      # Basis-point lookup table and allocate_payout()
tests/
└── test_bps_split.py     # Unit, boundary, invariant, and error-path tests
```

### Dependency Direction

- `bps_split.contracts` depends only on the Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`).
- `bps_split.allocator` depends on `bps_split.contracts` and standard library typing/mapping utilities (`types.MappingProxyType`, `typing.Final`).
- `bps_split.__init__` re-exports `FeeTier`, `SplitAllocation`, and `allocate_payout`.
- No circular imports, global mutable state, I/O, or floating-point arithmetic exist anywhere in the package.

---

## 2. Exact Public Definitions & Data Contracts

### 2.1 `src/bps_split/contracts.py`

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

#### Contract Design Notes
- **`FeeTier(StrEnum)` (REQ-1)**: Preserves exact member names and lowercase string values. Inherits `str` behavior for seamless JSON serialization and equality comparisons while remaining strongly typed.
- **`SplitAllocation(BaseModel)` (REQ-2)**:
  - Preserves exact field names and annotations (`fee_cents: int`, `net_cents: int`, `shares_cents: tuple[int, ...]`).
  - `extra="forbid"` rejects unexpected or malformed JSON fields during deserialization/validation.
  - `frozen=True` ensures allocation records are immutable value objects once constructed.

### 2.2 `src/bps_split/allocator.py`

```python
from types import MappingProxyType
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[MappingProxyType[FeeTier, int]] = MappingProxyType(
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

#### Lookup Table Design Notes
- **`TIER_BPS` (REQ-3)**: Uses an immutable `MappingProxyType[FeeTier, int]` lookup table rather than an `if/elif` chain, ensuring $O(1)$ resolution and preventing accidental runtime mutation.
- **`BPS_DENOMINATOR`**: Constant `10_000` (100% = 10,000 basis points) for exact integer floor division.

### 2.3 `src/bps_split/__init__.py`

```python
from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = ["FeeTier", "SplitAllocation", "allocate_payout"]
```

---

## 3. Algorithms & Mathematical Invariants

All arithmetic in `allocate_payout` uses Python arbitrary-precision `int` operations (`+`, `-`, `*`, `//`). Floating-point types (`float`) and true division (`/`) are strictly prohibited.

### 3.1 Step-by-Step Algorithm

1. **Validate Inputs**:
   - Check `gross_cents >= 0`; raise `ValueError` if `gross_cents < 0`.
   - Check `len(weights) > 0`; raise `ValueError` if `weights` is empty.
   - Check every `w` in `weights` satisfies `w > 0`; raise `ValueError` if any `w <= 0`.
   - Resolve `tier_bps = TIER_BPS.get(tier)`; raise `ValueError` if `tier` is not a valid `FeeTier` key in `TIER_BPS`.

2. **Compute Fee & Net Amount (REQ-7)**:
   - `fee_cents = (gross_cents * tier_bps) // 10_000`
   - `net_cents = gross_cents - fee_cents`
   - Because `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, it is guaranteed that `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

3. **Compute Weighted Base Shares (REQ-8)**:
   - `total_weight = sum(weights)` (guaranteed `total_weight >= len(weights) >= 1`).
   - `base_shares = [(net_cents * w) // total_weight for w in weights]`

4. **Distribute Remainder Deterministically (REQ-9)**:
   - `rem = net_cents - sum(base_shares)`
   - Construct the final immutable tuple:
     ```python
     shares_cents = tuple(
         base + (1 if idx < rem else 0)
         for idx, base in enumerate(base_shares)
     )
     ```

5. **Return Structured Result**:
   - Return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

### 3.2 Proof of Remainder Bounds & Cent Conservation (REQ-10)

Let $N = \text{net\_cents} \ge 0$, $k = \text{len}(\text{weights}) \ge 1$, $w_i \ge 1$ for $0 \le i < k$, and $W = \sum_{i=0}^{k-1} w_i \ge k$.

For each index $i$, the floor share $b_i = \lfloor \frac{N \cdot w_i}{W} \rfloor$ satisfies:
$$\frac{N \cdot w_i}{W} - 1 < b_i \le \frac{N \cdot w_i}{W}$$

Summing across all $k$ recipients:
$$N - k < \sum_{i=0}^{k-1} b_i \le N$$

Therefore, $\text{rem} = N - \sum_{i=0}^{k-1} b_i$ strictly satisfies:
$$0 \le \text{rem} < k$$

Consequently:
- Every index $0 \dots \text{rem} - 1$ exists within `0 .. len(weights) - 1`.
- Exactly `rem` recipients receive `+1` cent, so `sum(shares_cents) == sum(base_shares) + rem == net_cents`.
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents` holds unconditionally for all valid inputs, including `gross_cents == 0` (REQ-11) and arbitrarily large integers.

### 3.3 Complexity & Bounded Execution

- **Time Complexity**: $O(k)$ where $k = \text{len}(\text{weights})$ (single linear passes for validation, summing, base share calculation, and remainder distribution).
- **Space Complexity**: $O(k)$ for the base shares list and output `tuple[int, ...]`.
- **Termination**: All loops iterate strictly over finite `weights`; no recursion or unbounded iteration.

---

## 4. Error Handling & Validation Behavior

All invalid inputs fail fast with descriptive `ValueError` exceptions before any arithmetic is performed. Errors are never swallowed.

| Condition | Requirement | Exception & Message Pattern |
| :--- | :--- | :--- |
| `gross_cents < 0` | REQ-4 | `ValueError(f"gross_cents must be non-negative, got {gross_cents}")` |
| `len(weights) == 0` | REQ-5 | `ValueError("weights must be non-empty")` |
| Any `w <= 0` in `weights` | REQ-6 | `ValueError(f"all weights must be strictly positive, got {w} at index {idx}")` |
| `tier not in TIER_BPS` | REQ-3 | `ValueError(f"unsupported fee tier: {tier!r}")` |
| Unexpected JSON field on `SplitAllocation` | Data contract | `pydantic.ValidationError` (via `extra="forbid"`) |

### Validation Ordering
1. `gross_cents < 0` is checked first.
2. `not weights` is checked second.
3. Individual weight positivity (`w <= 0`) is checked third, reporting the offending value and index.
4. `tier` membership in `TIER_BPS` is checked fourth.

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

The `pytest` suite in `tests/test_bps_split.py` (REQ-12) will verify every requirement and acceptance scenario:

1. **Contract & Enum Tests (REQ-1, REQ-2)**:
   - Verify exact `FeeTier` members and string values.
   - Verify `SplitAllocation` field types, immutability, JSON serialization, and rejection of extra fields.
2. **Fee Tier Schedule Accuracy (REQ-3, REQ-7)**:
   - Parametrized tests across all five `FeeTier` members (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) verifying exact `fee_cents` and `net_cents`.
   - Small gross amounts where floor division yields `fee_cents == 0` (e.g., `gross_cents = 10`, `FeeTier.RETAIL`).
3. **Weighted Pro-Rata & Remainder Distribution (REQ-8, REQ-9, REQ-10)**:
   - Equal weights with remainder (`10_000`, `RETAIL`, `(1, 1, 1)` -> `fee=35`, `net=9_965`, `shares=(3322, 3322, 3321)`).
   - Uneven weights with remainder (`100`, `INTERNAL`, `(1, 2, 3)` -> `fee=0`, `net=100`, `shares=(17, 33, 50)`).
   - Single-recipient weight `(1,)` and multi-recipient non-uniform weights.
   - Strict conservation assertions (`fee_cents + net_cents == gross_cents`, `sum(shares_cents) == net_cents`, `fee_cents + sum(shares_cents) == gross_cents`) across varied gross amounts and weight tuples.
4. **Boundary & Large Integer Cases (REQ-11, REQ-7)**:
   - `gross_cents == 0` returning `fee_cents=0, net_cents=0, shares_cents=(0, ..., 0)`.
   - Very large integers (e.g., `10**18 + 7` cents) proving no floating-point precision loss.
5. **Validation Error Paths (REQ-4, REQ-5, REQ-6)**:
   - `gross_cents = -1` and large negative values raise `ValueError`.
   - `weights = ()` raises `ValueError`.
   - `weights` containing `0` or negative integers (e.g., `(2, 0, 3)`, `(2, -1, 3)`) raise `ValueError`.
   - Invalid tier value passed at runtime raises `ValueError`.
