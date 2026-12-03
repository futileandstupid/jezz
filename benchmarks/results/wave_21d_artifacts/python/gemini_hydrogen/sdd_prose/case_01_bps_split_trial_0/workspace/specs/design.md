# design.md
# Design: bps_split

## Architecture & Module Layout

The `bps_split` package is organized into two cohesive production modules and one test suite:

- `src/bps_split/__init__.py`: Package marker (optionally re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout`).
- `src/bps_split/contracts.py`: Domain types (`FeeTier`, `SplitAllocation`) and the authoritative basis-point lookup table (`TIER_BPS`). Has no dependency on `allocator.py`.
- `src/bps_split/allocator.py`: Validation and exact-integer payout allocation logic (`allocate_payout`). Depends only on `bps_split.contracts`.
- `tests/test_bps_split.py`: `pytest` unit test suite verifying all EARS requirements, acceptance scenarios, invariants, and error conditions.

## Data Contracts & Public Types (`src/bps_split/contracts.py`)

Target Python 3.14 with explicit type annotations, `enum.StrEnum`, and `pydantic.BaseModel`.

### `FeeTier`

```python
from enum import StrEnum
from types import MappingProxyType
from pydantic import BaseModel, ConfigDict

class FeeTier(StrEnum):
    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps
```

### `TIER_BPS` Lookup Table

To avoid `if/elif` chains (Article VI), basis-point rates are stored in an immutable lookup mapping:

```python
TIER_BPS: MappingProxyType[FeeTier, int] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)
```

### `SplitAllocation`

`SplitAllocation` models the immutable output record and rejects unexpected fields (`extra="forbid"`) per Article IV:

```python
class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

## Core Allocation Engine (`src/bps_split/allocator.py`)

### Public Signature

```python
from bps_split.contracts import TIER_BPS, FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

### Validation Helper (`_validate_inputs`)

A focused helper validates all preconditions before any arithmetic runs and returns the resolved `tier_bps: int`:

1. **Gross amount check (REQ-3)**: Reject `isinstance(gross_cents, bool)` or `not isinstance(gross_cents, int)` or `gross_cents < 0` with `ValueError("gross_cents must be a non-negative integer")`.
2. **Tier lookup**: Resolve `tier` against `TIER_BPS` (coercing or checking `FeeTier(tier)` if needed, or looking up `TIER_BPS.get(tier)`). If missing, raise `ValueError(f"Unsupported fee tier: {tier!r}")`.
3. **Weights non-empty check (REQ-4)**: If `len(weights) == 0`, raise `ValueError("weights must contain at least one positive integer")`.
4. **Positive weight check (REQ-5)**: Iterate through `weights` with index `i`; if `isinstance(w, bool)` or `not isinstance(w, int)` or `w <= 0`, raise `ValueError(f"weights[{i}] must be a positive integer, got {w!r}")`.

### Exact Integer Algorithm

All calculations use exact Python arbitrary-precision `int` arithmetic with zero `float` operations (Article III):

1. **Fee & Net Computation (REQ-6)**:
   ```python
   fee_cents = (gross_cents * tier_bps) // 10_000
   net_cents = gross_cents - fee_cents
   ```
   Because `0 <= tier_bps <= 35 < 10_000`, `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

2. **Pro-Rata Base & Remainder Distribution (REQ-7)**:
   ```python
   total_weight = sum(weights)
   base_shares = [(net_cents * w) // total_weight for w in weights]
   remainder = net_cents - sum(base_shares)
   shares_cents = tuple(
       base + (1 if idx < remainder else 0)
       for idx, base in enumerate(base_shares)
   )
   ```
   Since each `base_shares[i] = floor((net_cents * weights[i]) / total_weight)`, the sum of floors satisfies `0 <= net_cents - sum(base_shares) < len(weights)`. Therefore `0 <= remainder < len(weights)`, guaranteeing that distributing `+1` cent to indices `0 .. remainder - 1` is always in-bounds and deterministic.

3. **Result Construction (REQ-8)**:
   Return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

### Invariants & Complexity

- **Conservation Invariant**: `sum(shares_cents) == sum(base_shares) + remainder == net_cents`, and `fee_cents + net_cents == gross_cents`, so `fee_cents + sum(shares_cents) == gross_cents` holds identically for all valid inputs.
- **Bounded Execution (Article V)**: All loops iterate once over `weights` (`O(N)` time and `O(N)` space where `N = len(weights)`), with no recursion or unbounded iteration.

## Error-Handling Behavior

| Condition | Requirement | Exception | Message / Behavior |
|---|---|---|---|
| `gross_cents < 0` or non-int/bool | REQ-3 | `ValueError` | Descriptive error stating `gross_cents` must be a non-negative integer |
| `len(weights) == 0` | REQ-4 | `ValueError` | Descriptive error stating `weights` must not be empty |
| Any `w <= 0` or non-int/bool in `weights` | REQ-5 | `ValueError` | Descriptive error identifying the invalid index and value |
| Invalid/unknown `tier` | Art. V/VI | `ValueError` | Descriptive error identifying the unsupported `FeeTier` |
| Unexpected fields on `SplitAllocation` | Art. IV | `pydantic.ValidationError` | Rejected via `ConfigDict(extra="forbid")` |

## Verification Plan (`tests/test_bps_split.py`)

Unit tests using `pytest` will cover:

1. **Contract & Enum Tests (REQ-1, REQ-2)**:
   - Verify all 5 `FeeTier` enum values (`"retail"`, `"plus"`, `"prime"`, `"sovereign"`, `"internal"`) and their `TIER_BPS` mappings (`35, 20, 10, 3, 0`).
   - Verify `SplitAllocation` field types, immutability (`frozen=True`), and rejection of unexpected extra fields (`extra="forbid"`).
2. **Acceptance Scenarios (REQ-6, REQ-7, REQ-8)**:
   - `allocate_payout(10_000, FeeTier.RETAIL, (1, 1))` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(4_983, 4_982)`.
   - `allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))` -> `fee_cents=0`, `net_cents=100`, `shares_cents=(34, 33, 33)`.
   - `allocate_payout(0, FeeTier.PRIME, (2, 3))` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
3. **Validation & Edge Cases (REQ-3, REQ-4, REQ-5)**:
   - Negative `gross_cents` (`-1`) raises `ValueError`.
   - Empty `weights` (`()`) raises `ValueError`.
   - Zero or negative weights (`(2, 0, 1)`, `(2, -1)`) raise `ValueError`.
   - Single recipient (`weights=(1,)`), asymmetric weights (`(1, 2, 7)`), maximum remainder (`remainder == len(weights) - 1`), and large gross amounts (e.g. `10**12` cents) verifying exact conservation `fee_cents + sum(shares_cents) == gross_cents`.