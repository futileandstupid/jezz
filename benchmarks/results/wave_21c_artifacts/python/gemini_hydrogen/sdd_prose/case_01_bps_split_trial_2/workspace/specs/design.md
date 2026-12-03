# design.md
# Design: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Architecture Overview

The `bps_split` package is structured into two cohesive runtime modules and one test suite targeting **Python 3.14**:

- `src/bps_split/__init__.py`: Package public re-exports (`FeeTier`, `SplitAllocation`, `allocate_payout`).
- `src/bps_split/contracts.py`: Domain types, `FeeTier` enumeration, basis-point lookup table, and Pydantic output model `SplitAllocation`.
- `src/bps_split/allocator.py`: Validation and exact integer allocation algorithm (`allocate_payout`).
- `tests/test_bps_split.py`: `pytest` unit test suite verifying fee tiers, pro-rata splits, remainder distribution, conservation invariants, and `ValueError` fault handling.

### Dependency Graph

```text
tests/test_bps_split.py
        │
        ▼
src/bps_split/allocator.py ──▶ src/bps_split/contracts.py
                                      │
                                      ├──▶ enum.StrEnum
                                      └──▶ pydantic.BaseModel, pydantic.ConfigDict
```

All monetary calculations use Python arbitrary-precision `int` arithmetic exclusively; `float` is never used anywhere in the package.

---

## 2. Module Specifications & Public Interfaces

### 2.1 `src/bps_split/contracts.py`

Defines the domain vocabulary, lookup mapping, and immutable result schema.

```python
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict

BPS_DENOMINATOR: Final[int] = 10_000


class FeeTier(StrEnum):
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
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

#### Design Rationale
- `FeeTier(StrEnum)` satisfies Article II and REQ-1 with exact string values (`"retail"`, `"plus"`, `"prime"`, `"sovereign"`, `"internal"`).
- `TIER_BPS` provides an O(1) lookup table from `FeeTier` to integer basis points, avoiding `if`/`elif` chains (Article VI).
- `SplitAllocation` uses `ConfigDict(extra="forbid", frozen=True)` to reject unexpected fields when deserializing JSON (Article IV) and to guarantee immutability of allocation results.

---

### 2.2 `src/bps_split/allocator.py`

Implements input validation, exact basis-point fee deduction, and pro-rata remainder distribution.

```python
from bps_split.contracts import BPS_DENOMINATOR, TIER_BPS, FeeTier, SplitAllocation


def _validate_inputs(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> int:
    """Validate allocation inputs and return the tier's basis points."""


def _distribute_net(net_cents: int, weights: tuple[int, ...]) -> tuple[int, ...]:
    """Split net_cents pro-rata across positive weights, conserving every cent."""


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Deduct tier basis-point fee from gross_cents and split net_cents pro-rata."""
```

---

### 2.3 `src/bps_split/__init__.py`

Re-exports the public API (`FeeTier`, `SplitAllocation`, `allocate_payout`) via `__all__`.

---

## 3. Algorithms & Invariants

### 3.1 Exact Integer Fee Calculation (REQ-4)
Given validated `gross_cents >= 0` and `tier_bps = TIER_BPS[tier]`:

1. `fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`
2. `net_cents = gross_cents - fee_cents`

Because `0 <= tier_bps <= 35 < 10_000`, integer floor division guarantees:
- `0 <= fee_cents <= gross_cents`
- `0 <= net_cents <= gross_cents`
- `fee_cents + net_cents == gross_cents`

### 3.2 Exact Pro-Rata Split & Remainder Distribution (REQ-5)
Given `net_cents >= 0` and non-empty `weights` where every `w > 0`:

1. Compute total weight:
   `total_weight = sum(weights)` (guaranteed `total_weight >= len(weights) >= 1`).
2. Compute floor base shares for each recipient `i`:
   `base_shares = [(net_cents * w) // total_weight for w in weights]`
3. Compute undistributed remainder:
   `rem = net_cents - sum(base_shares)`
   By properties of integer floor division, `0 <= rem < len(weights)` always holds.
4. Distribute `+1` cent deterministically to the first `rem` recipients (`0 <= i < rem`):
   `shares_cents = tuple(base + (1 if idx < rem else 0) for idx, base in enumerate(base_shares))`

### 3.3 Conservation Invariant
For every valid call to `allocate_payout`:
- `len(shares_cents) == len(weights)`
- `all(share >= 0 for share in shares_cents)`
- `sum(shares_cents) == net_cents`
- `fee_cents + sum(shares_cents) == gross_cents`

---

## 4. Error Handling & Input Validation

`_validate_inputs` enforces fail-fast validation before any arithmetic is performed, raising descriptive `ValueError` exceptions without catching or suppressing errors:

| Condition | Exception | Message Pattern |
|---|---|---|
| `isinstance(gross_cents, bool)` or `not isinstance(gross_cents, int)` | `ValueError` | `"gross_cents must be an integer, got ..."` |
| `gross_cents < 0` | `ValueError` | `f"gross_cents must be non-negative, got {gross_cents}"` |
| `len(weights) == 0` | `ValueError` | `"weights must not be empty"` |
| Any `w` where `isinstance(w, bool)` or `not isinstance(w, int)` or `w <= 0` | `ValueError` | `f"all weights must be positive integers, got {w!r} at index {idx}"` |
| `tier not in TIER_BPS` | `ValueError` | `f"unsupported fee tier: {tier!r}"` |

---

## 5. Verification Plan (`tests/test_bps_split.py`)

The `pytest` suite will cover:
1. **Enum & Lookup Verification**: All five `FeeTier` members (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) and their exact basis-point values (`35`, `20`, `10`, `3`, `0`).
2. **Acceptance Scenarios**:
   - `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3322, 3322, 3321)`.
   - `allocate_payout(1_000, FeeTier.INTERNAL, (3, 1))` -> `fee_cents=0`, `net_cents=1_000`, `shares_cents=(750, 250)`.
   - `allocate_payout(999, tier, (2, 3))` for `PLUS` (`fee_cents=1`), `PRIME` (`fee_cents=0`), `SOVEREIGN` (`fee_cents=0`).
   - `allocate_payout(0, FeeTier.RETAIL, (1, 2))` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
3. **Conservation & Remainder Edge Cases**:
   - Single-recipient weight `(5,)` receives `net_cents` with zero remainder.
   - Remainder `rem == len(weights) - 1` distributes `+1` to all but the last recipient.
   - Large cent amounts (e.g., `10**12`) preserve exact `fee_cents + sum(shares_cents) == gross_cents`.
4. **Invalid Input Rejection**:
   - `gross_cents = -1` raises `ValueError`.
   - `weights = ()` raises `ValueError`.
   - `weights = (2, 0)` and `weights = (2, -1)` raise `ValueError`.
   - `SplitAllocation` rejects unexpected extra fields via `pydantic.ValidationError`.