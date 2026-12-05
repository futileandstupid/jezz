# design.md
# Design: `bps_split` Payout Allocation Package

## 1. Overview & Architectural Principles

The `bps_split` package implements deterministic, exact-integer basis-point (bps) fee deduction and weighted pro-rata payout allocation in cents for Python 3.14.

Key architectural constraints:
- **Exact Integer Arithmetic (Article III)**: All monetary calculations use Python arbitrary-precision `int` and floor division (`//`). Floating-point types (`float`) are never used.
- **Strict Conservation**: Every valid allocation satisfies `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`.
- **Lookup-Table Dispatch (Article VI)**: Fee tier basis points are resolved via an immutable `Mapping[FeeTier, int]` lookup table (`TIER_BPS`) rather than `if/elif` chains.
- **Input Containment & Fail-Fast Validation (Articles IV & V)**: Domain models forbid unexpected fields (`extra="forbid"`), and `allocate_payout` validates all inputs upfront, raising descriptive `ValueError` exceptions on invalid arguments.

## 2. Module Architecture & Package Layout

```text
src/
  bps_split/
    __init__.py      # Public package re-exports
    contracts.py     # Domain contracts: FeeTier, SplitAllocation
    allocator.py     # Fee lookup table (TIER_BPS) and allocate_payout
tests/
  test_bps_split.py  # pytest unit & boundary test suite
```

### Dependency Graph

- `bps_split.contracts` depends only on Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`).
- `bps_split.allocator` depends on `collections.abc.Mapping`, `types.MappingProxyType`, and `bps_split.contracts` (`FeeTier`, `SplitAllocation`).
- `bps_split.__init__` re-exports `FeeTier`, `SplitAllocation`, and `allocate_payout` for clean package-level imports.
- No cyclic dependencies exist.

## 3. Public Types, Enums, and Function Definitions

### 3.1 `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported settlement fee tiers."""

    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    """Immutable record of fee deduction and weighted pro-rata cent shares."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

**Design notes**:
- `FeeTier` inherits from `enum.StrEnum` (REQ-01) so members serialize naturally to lowercase string identifiers while remaining type-safe enum members.
- `SplitAllocation` uses `ConfigDict(extra="forbid", frozen=True)` to reject unexpected fields on deserialization (Article IV) and prevent post-construction mutation of financial records.

### 3.2 `src/bps_split/allocator.py`

```python
from collections.abc import Mapping
from types import MappingProxyType

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: int = 10_000

TIER_BPS: Mapping[FeeTier, int] = MappingProxyType({
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
})


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    """Deduct a tier-based bps fee and split the net cents pro-rata by weight."""
    ...
```

### 3.3 `src/bps_split/__init__.py`

```python
from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = ["FeeTier", "SplitAllocation", "allocate_payout"]
```

## 4. Algorithms & Mathematical Invariants

### 4.1 Fee & Net Calculation (REQ-05)

1. Resolve `tier_bps = TIER_BPS.get(tier)` via O(1) dictionary lookup.
2. Compute the integer fee using floor division:
   ```python
   fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
   ```
3. Compute the net distributable amount:
   ```python
   net_cents = gross_cents - fee_cents
   ```

Because `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, it is guaranteed that:
- `0 <= fee_cents <= gross_cents`
- `0 <= net_cents <= gross_cents`
- Sub-basis-point fees (e.g., `gross_cents = 100`, `tier_bps = 3` -> `300 // 10_000 == 0`) floor deterministically to `0`.

### 4.2 Weighted Pro-Rata Split & Remainder Distribution (REQ-06, REQ-07)

1. Compute `total_weight = sum(weights)`. Since `weights` is non-empty and every `w > 0`, `total_weight >= len(weights) >= 1`.
2. Compute floored base shares in a single bounded pass over `weights`:
   ```python
   base_shares = [(net_cents * w) // total_weight for w in weights]
   ```
3. Compute the undistributed remainder:
   ```python
   remainder = net_cents - sum(base_shares)
   ```
4. Distribute `remainder` by adding `+1` cent to the earliest `remainder` indices (`0 .. remainder - 1`):
   ```python
   shares_cents = tuple(
       base + (1 if idx < remainder else 0)
       for idx, base in enumerate(base_shares)
   )
   ```

### 4.3 Conservation & Complexity Proof

- **Remainder Bounds**: For each index `i`, `(net_cents * w_i) / total_weight - 1 < base_i <= (net_cents * w_i) / total_weight`. Summing over all `n = len(weights)` indices gives `net_cents - n < sum(base_shares) <= net_cents`, which implies `0 <= remainder < n`. Therefore, every cent of `remainder` is absorbed by indices `0 .. remainder - 1` without exceeding `n - 1`.
- **Conservation**:
  - `sum(shares_cents) == sum(base_shares) + remainder == net_cents`.
  - `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`.
- **Zero-Gross Boundary (REQ-07)**: When `gross_cents == 0`, `fee_cents == 0`, `net_cents == 0`, every `base_i == 0`, `remainder == 0`, and `shares_cents` is `(0,) * len(weights)`.
- **Bounded Execution**: Two linear passes over `weights` give `O(n)` time and `O(n)` space with no recursion or unbounded loops.

## 5. Input Validation & Error-Handling Behavior

`allocate_payout` performs eager validation before any arithmetic and raises descriptive `ValueError` exceptions without swallowing errors:

| Condition | Requirement | Exception & Message Pattern |
| --- | --- | --- |
| `gross_cents < 0` | REQ-03 | `ValueError(f"gross_cents must be non-negative, got {gross_cents}")` |
| `len(weights) == 0` | REQ-04 | `ValueError("weights must not be empty")` |
| Any `w <= 0` in `weights` | REQ-04 | `ValueError(f"all weights must be positive integers, got {weights!r}")` |
| `tier` not in `TIER_BPS` | REQ-05 | `ValueError(f"unsupported fee tier: {tier!r}")` |
| Unexpected fields in `SplitAllocation` | Art. IV | `pydantic.ValidationError` (subclass of `ValueError`) via `extra="forbid"` |

## 6. Verification Plan (`tests/test_bps_split.py`)

Unit tests using `pytest` will cover:
1. **Contract & Tier Mapping (REQ-01, REQ-02)**: Verify all `FeeTier` string values, `TIER_BPS` bps mappings, and `SplitAllocation` field types plus `extra="forbid"` rejection.
2. **Acceptance Scenarios**:
   - `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3322, 3322, 3321)`.
   - `allocate_payout(1_000, FeeTier.INTERNAL, (3, 7))` -> `fee_cents=0`, `net_cents=1_000`, `shares_cents=(300, 700)`.
   - `allocate_payout(100, FeeTier.SOVEREIGN, (1,))` -> `fee_cents=0`, `net_cents=100`, `shares_cents=(100,)`.
   - `allocate_payout(0, FeeTier.PRIME, (2, 3))` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
3. **Error Handling (REQ-03, REQ-04)**:
   - Negative `gross_cents` (`-1`) raises `ValueError`.
   - Empty `weights` (`()`) raises `ValueError`.
   - Non-positive weights (`(2, 0)`, `(2, -1)`) raise `ValueError`.
4. **Conservation Invariant Sweep**: Parameterized checks across all `FeeTier` values, prime/large `gross_cents`, and varied `weights` confirming `fee_cents + sum(shares_cents) == gross_cents` and `all(isinstance(s, int) for s in result.shares_cents)`.
