# Design Document: bps_split

## 1. Overview

This document defines the technical design for the `bps_split` package targeting Python 3.14. The package provides deterministic, exact-integer basis-point (bps) fee deduction and pro-rata payout splitting for monetary amounts denominated in integer cents, strictly conserving total cents without floating-point arithmetic.

## 2. Module Architecture & File Layout

```text
src/
  bps_split/
    __init__.py      # Optional package marker / public re-exports
    contracts.py     # Domain enums and Pydantic v2 data models
    allocator.py     # Basis-point lookup table, input validation, and exact allocation logic
tests/
  test_bps_split.py  # pytest unit tests covering normal flows, edge cases, and invariants
```

### Dependency Direction
- `bps_split.contracts` has no internal package dependencies; it depends only on `enum.StrEnum` and `pydantic`.
- `bps_split.allocator` imports `FeeTier` and `SplitAllocation` from `bps_split.contracts`.
- `tests/test_bps_split.py` imports `FeeTier`, `SplitAllocation`, and `allocate_payout` from `bps_split`.

## 3. Public Types, Enums & Function Definitions

### 3.1 `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported fee tiers mapped to basis-point rates."""

    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    """Immutable-style structured result of a fee deduction and pro-rata split."""

    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

#### Contract Notes
- `FeeTier` uses `enum.StrEnum` so enum members serialize cleanly as lowercase strings (`"retail"`, `"plus"`, `"prime"`, `"sovereign"`, `"internal"`).
- `SplitAllocation` subclasses `pydantic.BaseModel` with `extra="forbid"` (per Article IV) to reject unexpected fields during model validation while validating `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.

### 3.2 `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation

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
    """Deduct a basis-point fee from gross_cents and split net_cents pro-rata."""
    ...
```

## 4. Algorithms & Exact Integer Arithmetic

All monetary calculations use Python's arbitrary-precision `int` and floor division (`//`). `float` is never used anywhere in the calculation path.

### 4.1 Fee Tier Resolution (REQ-1)
`TIER_BPS` maps each `FeeTier` member directly to its integer basis-point rate (`35`, `20`, `10`, `3`, `0`), avoiding `if/elif` chains (Article VI).

### 4.2 Fee & Net Calculation (REQ-5)
Given `gross_cents >= 0` and `tier_bps = TIER_BPS[tier]`:
1. `fee_cents = (gross_cents * tier_bps) // 10_000`
2. `net_cents = gross_cents - fee_cents`

Because `0 <= tier_bps <= 35 < 10_000`, `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

### 4.3 Pro-Rata Base & Remainder Distribution (REQ-6, REQ-7)
Given non-empty `weights` where every `w > 0`:
1. `total_weight = sum(weights)` (guaranteed `> 0`).
2. Compute base shares using exact floor division:
   `base_shares = [(net_cents * weight) // total_weight for weight in weights]`
3. Compute the undistributed remainder:
   `remainder = net_cents - sum(base_shares)`
4. Distribute `+1` cent deterministically to leading indices `0` through `remainder - 1` inclusive:
   `shares_cents = tuple(base + (1 if idx < remainder else 0) for idx, base in enumerate(base_shares))`

### 4.4 Cent Conservation Invariant
For each index `i`, `(net_cents * w_i) // total_weight > (net_cents * w_i) / total_weight - 1`. Summing over all `n = len(weights)` recipients yields:
`net_cents - n < sum(base_shares) <= net_cents`, which guarantees `0 <= remainder < len(weights)`.
Adding `1` cent to exactly `remainder` leading elements ensures:
- `sum(shares_cents) == sum(base_shares) + remainder == net_cents`
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`

## 5. Error Handling & Input Validation

`allocate_payout` validates inputs eagerly before performing arithmetic and raises descriptive `ValueError` exceptions (Article V):

| Condition | Requirement | Exception Raised |
|---|---|---|
| `gross_cents < 0` | REQ-2 | `ValueError("gross_cents must be non-negative")` |
| `len(weights) == 0` | REQ-3 | `ValueError("weights must not be empty")` |
| `any(w <= 0 for w in weights)` | REQ-4 | `ValueError("all weights must be positive integers")` |
| `tier not in TIER_BPS` | REQ-1 / Article V | `ValueError(f"Unsupported fee tier: {tier!r}")` |

No exceptions are caught or suppressed silently.

## 6. Verification Strategy (`tests/test_bps_split.py`)

Unit tests using `pytest` will verify:
1. **Standard split & fee deduction:** `allocate_payout(10_000, FeeTier.RETAIL, (1, 1))` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(4_983, 4_982)`.
2. **Remainder distribution:** `allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))` -> `fee_cents=0`, `net_cents=100`, `shares_cents=(34, 33, 33)`.
3. **Zero gross amount:** `allocate_payout(0, FeeTier.PRIME, (2, 3))` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
4. **All fee tiers:** `RETAIL` (35), `PLUS` (20), `PRIME` (10), `SOVEREIGN` (3), `INTERNAL` (0) on `gross_cents=10_000` with `weights=(1,)`.
5. **Validation errors:** `ValueError` raised for negative `gross_cents`, empty `weights`, zero weight, negative weight, and invalid `tier`.
6. **Conservation & contract checks:** Assert `sum(res.shares_cents) == res.net_cents`, `res.fee_cents + sum(res.shares_cents) == gross_cents`, and `SplitAllocation` rejects unexpected extra fields.