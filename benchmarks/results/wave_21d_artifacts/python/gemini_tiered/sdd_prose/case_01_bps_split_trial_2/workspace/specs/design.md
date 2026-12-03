# Design: `bps_split` Payout Allocation Package

## 1. Architecture Overview

The `bps_split` package implements deterministic, exact integer-arithmetic basis-point (bps) fee deduction and weighted pro-rata payout allocation in integer cents for Python 3.14. The architecture separates domain data contracts from allocation logic so each module maintains a single cohesive responsibility.

### 1.1 Module Layout

- `src/bps_split/__init__.py` — Package facade re-exporting the public API (`FeeTier`, `SplitAllocation`, `allocate_payout`) via `__all__`.
- `src/bps_split/contracts.py` — Domain types (`FeeTier` enum and `SplitAllocation` Pydantic model) with strict schema validation.
- `src/bps_split/allocator.py` — Basis-point lookup table, input validation, exact integer fee computation, and weighted pro-rata allocation (`allocate_payout`).
- `tests/test_bps_split.py` — Automated `pytest` verification suite covering fee tiers, remainder distribution, invariants, edge cases, and error handling.

### 1.2 Dependency Flow

```text
src/bps_split/__init__.py
  ├── src/bps_split/contracts.py   (FeeTier, SplitAllocation)
  └── src/bps_split/allocator.py   (allocate_payout -> depends on contracts.py)
```

`contracts.py` has no internal package dependencies. `allocator.py` depends only on `contracts.py` and the Python standard library (`collections.abc`, `typing`).

---

## 2. Exact Public Interfaces & Data Models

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
    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

#### Contract Design Notes
- `FeeTier` inherits from `enum.StrEnum`, providing strongly typed, string-comparable tier identifiers.
- `SplitAllocation` uses `ConfigDict(extra="forbid")` to reject any unexpected or malformed fields at validation time (Article IV).
- `shares_cents` is typed as `tuple[int, ...]` to enforce immutable, ordered cent allocations.

### 2.2 `src/bps_split/allocator.py`

```python
from collections.abc import Mapping
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[Mapping[FeeTier, int]] = {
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
) -> SplitAllocation: ...
```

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

All monetary calculations use Python's arbitrary-precision `int` and floor division (`//`). Floating-point arithmetic (`float`, `/`) is never used.

### 3.1 Fee Tier Resolution
- Look up `tier_bps` directly from `TIER_BPS` using dictionary membership / `.get()`.
- Avoid `if/elif` branching for tier-to-bps mapping (Article VI).
- Validate that `isinstance(tier, FeeTier)` and `tier in TIER_BPS` before lookup so raw invalid values or unsupported tiers raise a descriptive `ValueError`.

### 3.2 Exact Fee & Net Calculation
Given validated `gross_cents >= 0` and `tier_bps` in `{0, 3, 10, 20, 35}`:

1. `fee_cents = (gross_cents * tier_bps) // 10_000`
2. `net_cents = gross_cents - fee_cents`

Since `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, it is guaranteed that `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

### 3.3 Weighted Pro-Rata Allocation & Remainder Distribution
Given validated `weights: tuple[int, ...]` with `n = len(weights) >= 1` and all `w > 0`:

1. Compute `total_weight = sum(weights)` (guaranteed `>= n >= 1`).
2. Compute exact floor base shares in a single pass:
   ```python
   base_shares = [(net_cents * w) // total_weight for w in weights]
   ```
3. Compute the undistributed remainder:
   ```python
   rem = net_cents - sum(base_shares)
   ```
4. Distribute `rem` cents deterministically by adding `+1` cent to each index `i` in `range(rem)`:
   ```python
   shares_cents = tuple(
       share + (1 if idx < rem else 0)
       for idx, share in enumerate(base_shares)
   )
   ```
5. Construct and return:
   ```python
   return SplitAllocation(
       fee_cents=fee_cents,
       net_cents=net_cents,
       shares_cents=shares_cents,
   )
   ```

### 3.4 Mathematical Guarantees & Complexity
- **Remainder Bound (`0 <= rem < len(weights)`)**: For each recipient `i`, `(net_cents * weights[i]) // total_weight > (net_cents * weights[i]) / total_weight - 1`. Summing across all `n` recipients yields `sum(base_shares) > net_cents - n`, hence `0 <= rem <= n - 1`. Indexing `0 .. rem - 1` is therefore always strictly in bounds.
- **Exact Cent Conservation**:
  - `sum(shares_cents) == sum(base_shares) + rem == net_cents`
  - `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`
- **Length Preservation**: `len(shares_cents) == len(weights)`.
- **Bounded Execution**: Time and space complexity are strictly `O(n)` where `n = len(weights)`, with no recursion or unbounded loops (Article V).

---

## 4. Input Validation & Error Handling

`allocate_payout` performs fail-fast validation before any arithmetic and raises descriptive `ValueError` exceptions without silently catching or swallowing errors (Article V).

| Condition | Check | Exception & Message Behavior |
|---|---|---|
| Negative gross amount | `gross_cents < 0` (also guard against `bool` if needed: `isinstance(gross_cents, bool)` or `not isinstance(gross_cents, int)`) | `ValueError("gross_cents must be a non-negative integer")` |
| Unsupported / invalid tier | `not isinstance(tier, FeeTier) or tier not in TIER_BPS` | `ValueError(f"Unsupported fee tier: {tier!r}")` |
| Empty weights | `len(weights) == 0` | `ValueError("weights must contain at least one positive integer")` |
| Non-positive weight | Any `w <= 0` in `weights` | `ValueError(f"All weights must be positive integers; got {w} at index {idx}")` |
| Unexpected fields on `SplitAllocation` | Enforced by Pydantic `ConfigDict(extra="forbid")` | `pydantic.ValidationError` |

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

The `pytest` test suite will verify all requirements and acceptance scenarios:

1. **All Fee Tiers (`FeeTier`)**: Parametrized test across `RETAIL` (35 bps), `PLUS` (20 bps), `PRIME` (10 bps), `SOVEREIGN` (3 bps), and `INTERNAL` (0 bps) at `gross_cents = 100_000`, `weights = (1,)`.
2. **Standard Remainder Distribution**: `gross_cents = 10_000`, `FeeTier.RETAIL`, `weights = (1, 1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3_322, 3_322, 3_321)`.
3. **Asymmetric Weights & Remainder**: `gross_cents = 1_000`, `FeeTier.INTERNAL`, `weights = (1, 2, 4)` -> `fee_cents=0`, `net_cents=1_000`, `shares_cents=(143, 286, 571)`.
4. **Exact Divisible Splits**: Cases where `rem == 0` confirming no extra cents are added.
5. **Zero Gross Payout**: `gross_cents = 0`, `FeeTier.RETAIL`, `weights = (2, 3)` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
6. **Single-Recipient & Small-Amount Edge Cases**: Single weight `(1,)`, very small `gross_cents` (e.g., `1`, `2`, `99`) where `fee_cents == 0` and `net_cents < len(weights)`.
7. **Cent Conservation Invariant**: Assert `len(result.shares_cents) == len(weights)`, `sum(result.shares_cents) == result.net_cents`, and `result.fee_cents + sum(result.shares_cents) == gross_cents` across varied inputs including large integer amounts.
8. **Validation & Rejection Tests**:
   - Negative `gross_cents` (`-1`, `-10_000`) raises `ValueError`.
   - Empty `weights` (`()`) raises `ValueError`.
   - Zero or negative weights (`(5, 0, 2)`, `(5, -1)`, `(0,)`) raise `ValueError`.
   - Invalid `tier` (e.g., `"unknown"`) raises `ValueError`.
   - Extra field passed to `SplitAllocation(..., unexpected=1)` raises `ValidationError`.
