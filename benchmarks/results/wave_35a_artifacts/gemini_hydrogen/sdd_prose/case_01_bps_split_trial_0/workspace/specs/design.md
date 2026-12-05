# design.md
# Architecture & Design: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package implements deterministic, exact-integer basis-points (`bps`) fee calculation and remainder-conserving pro-rata cent allocation across weighted recipients. It targets **Python 3.14**, uses `enum.StrEnum` and `pydantic.BaseModel` for domain contracts, and strictly avoids floating-point arithmetic (`float`) in all monetary calculations.

---

## 2. Module Architecture & File Layout

```text
src/
  bps_split/
    __init__.py      # Re-exports public contracts and allocate_payout
    contracts.py     # FeeTier enum and SplitAllocation Pydantic model
    allocator.py     # TIER_BPS lookup table, validation, and allocate_payout
tests/
  test_bps_split.py  # pytest unit tests covering all tiers, splits, and errors
```

### Responsibility Boundaries
- **`bps_split.contracts`**: Defines immutable, typed data contracts (`FeeTier`, `SplitAllocation`) with zero business logic.
- **`bps_split.allocator`**: Holds the fee-tier basis-points lookup table (`TIER_BPS`), input validation helpers, and the `allocate_payout` function.
- **`bps_split.__init__`**: Exposes `FeeTier`, `SplitAllocation`, and `allocate_payout` at the package root.

---

## 3. Public Types, Enums & Function Signatures

### 3.1 `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported payout fee tiers expressed as string identifiers."""

    RETAIL = "retail"       # 35 bps
    PLUS = "plus"           # 20 bps
    PRIME = "prime"         # 10 bps
    SOVEREIGN = "sovereign" # 3 bps
    INTERNAL = "internal"   # 0 bps


class SplitAllocation(BaseModel):
    """Exact-integer breakdown of a payout into fee, net, and recipient shares."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

- `ConfigDict(frozen=True, extra="forbid")` ensures allocation records are immutable value objects and reject unexpected fields during deserialization.

### 3.2 `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: int = 10_000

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

---

## 4. Algorithms & Exact-Integer Invariants

### 4.1 Lookup-Table Fee Resolution (REQ-1)
Instead of `if/elif` branching, `allocate_payout` resolves the basis-points rate directly via `TIER_BPS`:
- `FeeTier.RETAIL` -> `35`
- `FeeTier.PLUS` -> `20`
- `FeeTier.PRIME` -> `10`
- `FeeTier.SOVEREIGN` -> `3`
- `FeeTier.INTERNAL` -> `0`

If `tier` is not a key in `TIER_BPS`, a descriptive `ValueError` is raised.

### 4.2 Fee & Net Calculation (REQ-5)
Using pure `int` arithmetic with `BPS_DENOMINATOR = 10_000`:

```python
fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR
net_cents = gross_cents - fee_cents
```

- Because `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, `0 <= fee_cents <= gross_cents` and `net_cents >= 0`.
- No `float` operations or `math` rounding functions are used.

### 4.3 Pro-Rata Base Shares & Remainder Distribution (REQ-6, REQ-7)
Given `weights = (w_0, w_1, ..., w_{n-1})` with `w_i > 0` and `total_weight = sum(weights)`:

1. **Base shares**:
   ```python
   base_shares = [(net_cents * weight) // total_weight for weight in weights]
   ```
2. **Remainder calculation**:
   ```python
   remainder = net_cents - sum(base_shares)
   ```
   Because each floor division loses strictly less than `1` cent, `0 <= remainder < len(weights)` is guaranteed mathematically.
3. **Deterministic `+1` cent distribution**:
   ```python
   shares_cents = tuple(
       share + (1 if idx < remainder else 0)
       for idx, share in enumerate(base_shares)
   )
   ```
   The earliest `remainder` indices (`0 .. remainder - 1`) each receive `+1` cent.
4. **Strict conservation invariant**:
   - `sum(shares_cents) == net_cents`
   - `fee_cents + sum(shares_cents) == gross_cents`

### 4.4 Complexity
- **Time complexity**: $O(n)$ where $n = \text{len}(\text{weights})$.
- **Space complexity**: $O(n)$ for `base_shares` and `shares_cents`.

---

## 5. Input Validation & Error-Handling Behavior

All validation runs before any allocation computation (fail-fast):

| Condition | Requirement | Exception & Message |
|---|---|---|
| `gross_cents < 0` | REQ-2 | `ValueError("gross_cents must be non-negative")` |
| `len(weights) == 0` | REQ-3 | `ValueError("weights must not be empty")` |
| Any `w <= 0` in `weights` | REQ-4 | `ValueError("all weights must be positive integers")` |
| Unknown `tier` not in `TIER_BPS` | REQ-1 | `ValueError(f"unsupported fee tier: {tier!r}")` |

Helper decomposition in `allocator.py`:
- `_validate_inputs(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> int`: performs all checks above and returns the resolved `tier_bps` integer.
- `allocate_payout(...)` calls `_validate_inputs`, computes `fee_cents`, `net_cents`, and `shares_cents`, and returns `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

No exceptions are caught or swallowed.

---

## 6. Verification Plan (`tests/test_bps_split.py`)

Unit tests using `pytest` will verify:
1. **Standard retail split with remainder**: `gross_cents=10_000`, `FeeTier.RETAIL`, `weights=(1, 1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3322, 3322, 3321)`.
2. **Zero gross payout**: `gross_cents=0`, `FeeTier.PRIME`, `weights=(2, 3)` -> `SplitAllocation(fee_cents=0, net_cents=0, shares_cents=(0, 0))`.
3. **Internal zero-fee tier**: `gross_cents=1_005`, `FeeTier.INTERNAL`, `weights=(1, 2, 3)` -> `fee_cents=0`, `net_cents=1_005`, `sum(shares_cents) == 1_005`.
4. **Parametrized tier mapping**: All 5 `FeeTier` members map to `35`, `20`, `10`, `3`, `0` bps for `gross_cents=10_000`, `weights=(1,)`.
5. **Conservation invariant across uneven weights**: Arbitrary positive weights and gross amounts always satisfy `fee_cents + sum(shares_cents) == gross_cents`.
6. **Validation errors**:
   - `gross_cents = -1` raises `ValueError`.
   - `weights = ()` raises `ValueError`.
   - `weights = (2, 0, 1)` and `weights = (2, -1, 1)` raise `ValueError`.
7. **Contract immutability & strictness**: `SplitAllocation` rejects unexpected extra fields via Pydantic `ValidationError`.
