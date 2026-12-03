# Design: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Architecture Overview

The `bps_split` package implements deterministic, exact-integer fee deduction and pro-rata payout allocation for Python 3.14. All monetary values are represented as integer cents (`int`), and all calculations use integer multiplication and floor division (`//`) to guarantee strict cent conservation without floating-point arithmetic.

### 1.1 Module Layout

```text
src/
  bps_split/
    __init__.py      # Package marker / public re-exports
    contracts.py     # Data models and enums (FeeTier, SplitAllocation)
    allocator.py     # Fee lookup table and allocate_payout implementation
tests/
  test_bps_split.py  # pytest suite covering tiers, splits, invariants, and errors
```

## 2. Public Interfaces & Data Models

### 2.1 `src/bps_split/contracts.py`

Defines the domain enum and structured output model using `enum.StrEnum` and `pydantic.BaseModel`.

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported payout fee tiers expressed as string identifiers."""

    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    """Immutable allocation result conserving total gross cents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

- `FeeTier`: `StrEnum` preserving exact member names and lowercase string values.
- `SplitAllocation`: `BaseModel` with `extra="forbid"` (rejecting unexpected fields during deserialization) and exact field names `fee_cents`, `net_cents`, and `shares_cents`.

### 2.2 `src/bps_split/allocator.py`

Contains the basis-point lookup table and the single public allocation function.

```python
from types import MappingProxyType
from bps_split.contracts import FeeTier, SplitAllocation

BASIS_POINTS_DENOMINATOR: int = 10_000

FEE_TIER_BPS: MappingProxyType[FeeTier, int] = MappingProxyType(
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

## 3. Algorithms & Control Flow

### 3.1 Fee Tier Resolution (REQ-1)

`allocate_payout` resolves `tier` via `FEE_TIER_BPS`, avoiding `if/elif` chains:

1. Look up `tier_bps = FEE_TIER_BPS.get(tier)`.
2. If `tier_bps is None`, raise `ValueError(f"Unsupported fee tier: {tier!r}")`.

### 3.2 Input Validation (REQ-2, REQ-3)

Validation runs before any arithmetic:

1. **Gross amount check:** If `gross_cents < 0`, raise `ValueError(f"gross_cents must be non-negative, got {gross_cents}")`.
2. **Non-empty weights check:** If `not weights` (`len(weights) == 0`), raise `ValueError("weights must not be empty")`.
3. **Positive weight check:** If `any(w <= 0 for w in weights)`, raise `ValueError("all weights must be positive integers")`.

### 3.3 Exact Integer Fee & Net Calculation (REQ-4)

Using pure integer arithmetic (`int` only, no `float`):

```python
fee_cents = (gross_cents * tier_bps) // BASIS_POINTS_DENOMINATOR
net_cents = gross_cents - fee_cents
```

Because `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents` hold unconditionally.

### 3.4 Pro-Rata Base & Remainder Distribution (REQ-5, REQ-6)

1. Compute total weight:
   ```python
   total_weight = sum(weights)
   ```
2. Compute floor-divided base shares for each recipient:
   ```python
   base_shares = [(net_cents * w) // total_weight for w in weights]
   ```
3. Compute non-negative remainder:
   ```python
   remainder = net_cents - sum(base_shares)
   ```
   Since each term `(net_cents * w) // total_weight` drops a fractional part strictly less than `1`, the sum of `n = len(weights)` dropped fractions satisfies `0 <= remainder < n`.
4. Distribute `+1` cent to leading indices `0 .. remainder - 1`:
   ```python
   shares_cents = tuple(
       base + (1 if idx < remainder else 0)
       for idx, base in enumerate(base_shares)
   )
   ```
5. Return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

### 3.5 Conservation Invariants

- `sum(shares_cents) == sum(base_shares) + remainder == net_cents`
- `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`
- `len(shares_cents) == len(weights)`
- Every element of `shares_cents` is `>= 0`.

## 4. Error-Handling Behavior

| Condition | Exception | Message / Behavior |
|---|---|---|
| `gross_cents < 0` | `ValueError` | Descriptive message indicating `gross_cents` must be non-negative |
| `weights == ()` | `ValueError` | Descriptive message indicating `weights` must not be empty |
| Any `w <= 0` in `weights` | `ValueError` | Descriptive message indicating all weights must be positive |
| Unknown `tier` value | `ValueError` | Descriptive message indicating unsupported fee tier |

No exceptions are swallowed; invalid inputs fail fast before allocation.

## 5. Verification Plan (`tests/test_bps_split.py`)

Unit tests using `pytest` will cover:

1. **Standard fee deduction & even split:** `gross_cents=100_000`, `FeeTier.RETAIL`, `weights=(1, 1)` -> `fee_cents=350`, `net_cents=99_650`, `shares_cents=(49_825, 49_825)`.
2. **Remainder distribution to leading indices:** `gross_cents=10_000`, `FeeTier.INTERNAL`, `weights=(1, 1, 1)` -> `shares_cents=(3_334, 3_333, 3_333)`.
3. **Zero gross amount:** `gross_cents=0`, `FeeTier.PLUS`, `weights=(3, 7)` -> `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
4. **All fee tiers (`@pytest.mark.parametrize`):** `gross_cents=10_000`, `weights=(1,)` across `RETAIL` (35), `PLUS` (20), `PRIME` (10), `SOVEREIGN` (3), `INTERNAL` (0).
5. **Conservation invariant across varied inputs:** Verify `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`.
6. **Rejection paths (`pytest.raises(ValueError)`):**
   - `gross_cents = -1`
   - `weights = ()`
   - `weights = (2, 0, 1)` and `weights = (2, -1)`
