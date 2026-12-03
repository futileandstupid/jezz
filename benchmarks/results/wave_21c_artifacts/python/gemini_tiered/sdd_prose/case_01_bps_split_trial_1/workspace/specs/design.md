# Design Document: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Architecture Overview

The `bps_split` package implements deterministic, exact integer basis-point fee deduction and weighted pro-rata payout allocation targeting **Python 3.14**. All monetary amounts are represented strictly as integer cents (`int`); floating-point arithmetic (`float`) is prohibited throughout the package to guarantee exact cent conservation.

### 1.1 Module Layout

```text
src/
└── bps_split/
    ├── __init__.py      # Public package re-exports (FeeTier, SplitAllocation, TIER_BPS, allocate_payout)
    ├── contracts.py     # Domain enum (FeeTier) and strict Pydantic output contract (SplitAllocation)
    └── allocator.py     # Tier BPS lookup table (TIER_BPS) and allocation engine (allocate_payout)
tests/
└── test_bps_split.py    # pytest unit test suite for all tiers, invariants, edge cases, and error paths
```

### 1.2 Dependency Graph

- `bps_split.contracts` depends only on the Python standard library (`enum.StrEnum`) and `pydantic` (`BaseModel`, `ConfigDict`).
- `bps_split.allocator` depends solely on `bps_split.contracts`.
- `bps_split.__init__` re-exports the public surface from `contracts` and `allocator`.
- No I/O, filesystem, network, or mutable global state is involved; `allocate_payout` is a pure, deterministic function.

---

## 2. Public Types, Constants & Function Signatures

### 2.1 `src/bps_split/contracts.py`

Defines the immutable domain enum and validated output record:

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

- **`FeeTier(StrEnum)`**: Enumerates the five supported fee tiers with lowercase string values.
- **`SplitAllocation(BaseModel)`**: Encapsulates the allocation result. `ConfigDict(extra="forbid")` ensures Pydantic raises `ValidationError` whenever unexpected or malformed fields are passed during construction or validation.

### 2.2 `src/bps_split/allocator.py`

Defines the basis-point lookup table and allocation function:

```python
from bps_split.contracts import FeeTier, SplitAllocation

BASIS_POINTS_DENOMINATOR: int = 10_000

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

- **`TIER_BPS`**: O(1) dictionary mapping each `FeeTier` to its integer basis-point rate, replacing any `if/elif` branching (Constitution Article VI, REQ-8).
- **`allocate_payout`**: Validates inputs, computes exact integer fee and net amounts, distributes base shares and remainder cents, and returns a `SplitAllocation` instance.

### 2.3 `src/bps_split/__init__.py`

Re-exports `FeeTier`, `SplitAllocation`, `TIER_BPS`, and `allocate_payout` via `__all__` for ergonomic imports while preserving direct submodule paths (`bps_split.contracts`, `bps_split.allocator`).

---

## 3. Algorithms & Mathematical Invariants

### 3.1 Basis-Point Fee Deduction

Given validated `gross_cents >= 0` and `tier_bps = TIER_BPS[tier]` (where `0 <= tier_bps <= 10_000`):

```python
fee_cents = (gross_cents * tier_bps) // BASIS_POINTS_DENOMINATOR
net_cents = gross_cents - fee_cents
```

- Uses Python's arbitrary-precision exact integer multiplication and floor division (`//`).
- Avoids overflow for arbitrarily large `gross_cents` values and eliminates IEEE-754 floating-point drift.
- Guarantees `0 <= fee_cents <= gross_cents` and `fee_cents + net_cents == gross_cents`.

### 3.2 Pro-Rata Share Calculation & Remainder Distribution

Given `net_cents >= 0` and `weights = (w_0, w_1, ..., w_{n-1})` with `n >= 1` and all `w_i > 0`:

1. **Total weight**:
   ```python
   total_weight = sum(weights)
   ```
   Since `n >= 1` and every `w_i >= 1`, `total_weight >= n >= 1` (division by zero is impossible).

2. **Base shares (floor division)**:
   ```python
   base_shares = [(net_cents * weight) // total_weight for weight in weights]
   ```

3. **Remainder cents**:
   ```python
   rem = net_cents - sum(base_shares)
   ```

4. **Deterministic remainder allocation (`0 .. rem - 1`)**:
   ```python
   shares_cents = tuple(
       base + (1 if index < rem else 0)
       for index, base in enumerate(base_shares)
   )
   ```

### 3.3 Proof of Bounds & Conservation Invariants

For each recipient `i` in `0 .. n - 1`, floor division satisfies:

$$
\frac{\text{net\_cents} \cdot w_i}{\text{total\_weight}} - 1 < \text{base}_i \le \frac{\text{net\_cents} \cdot w_i}{\text{total\_weight}}
$$

Summing over all `n` recipients:

$$
\text{net\_cents} - n < \sum_{i=0}^{n-1} \text{base}_i \le \text{net\_cents}
$$

Therefore:
- `0 <= rem < n` strictly holds for every valid input.
- Exactly `rem` leading indices (`0, 1, ..., rem - 1`) receive `+1` cent, which is always within bounds (`rem <= n - 1`).
- **Net conservation**: `sum(shares_cents) == sum(base_shares) + rem == net_cents`.
- **Gross conservation**: `fee_cents + sum(shares_cents) == fee_cents + net_cents == gross_cents`.

### 3.4 Complexity

- **Time Complexity**: $O(n)$ where $n = \text{len}(\text{weights})$ (bounded single-pass iterations; no recursion or unbounded loops).
- **Space Complexity**: $O(n)$ for the intermediate `base_shares` list and resulting `shares_cents` tuple.

---

## 4. Validation & Error-Handling Behavior

All invalid inputs fail fast with descriptive `ValueError` messages (no silent fallbacks or swallowed exceptions):

| Condition | Check in `allocate_payout` | Exception Raised |
| :--- | :--- | :--- |
| Negative gross payout (REQ-4) | `gross_cents < 0` | `ValueError("gross_cents must be non-negative")` |
| Invalid or unknown fee tier (REQ-7) | `not isinstance(tier, FeeTier) or tier not in TIER_BPS` | `ValueError(f"Unsupported fee tier: {tier!r}")` |
| Empty weights tuple (REQ-5) | `len(weights) == 0` | `ValueError("weights must not be empty")` |
| Non-positive weight (REQ-6) | `any(w <= 0 for w in weights)` | `ValueError("All weights must be strictly positive integers")` |
| Unexpected field on `SplitAllocation` (REQ-3) | Enforced by Pydantic `ConfigDict(extra="forbid")` | `pydantic.ValidationError` |

> **Note on `StrEnum` membership**: Because `FeeTier` subclasses `StrEnum`, a plain `str` such as `"retail"` compares equal to `FeeTier.RETAIL` in dictionary lookups. Checking `isinstance(tier, FeeTier)` alongside `tier in TIER_BPS` ensures non-`FeeTier` values are strictly rejected per REQ-7.

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

Unit tests authored with `pytest` will cover:

1. **All five `FeeTier` rates** (`RETAIL` 35 bps, `PLUS` 20 bps, `PRIME` 10 bps, `SOVEREIGN` 3 bps, `INTERNAL` 0 bps) using parameterized tests verifying exact `fee_cents`, `net_cents`, and `shares_cents`.
2. **Remainder distribution**:
   - Even split with `rem == 0`.
   - Single-cent remainder (`gross_cents=100`, `INTERNAL`, `weights=(1, 1, 1)` -> `(34, 33, 33)`).
   - Multi-cent remainder (`gross_cents=10`, `INTERNAL`, `weights=(1, 1, 1, 1)` -> `(3, 3, 2, 2)`).
   - Asymmetric weights with non-zero fee tiers (verifying exact `base_i` + leading `+1` for `0 .. rem - 1`).
3. **Boundary & scale cases**:
   - `gross_cents == 0` yielding `fee_cents == 0`, `net_cents == 0`, and all-zero `shares_cents`.
   - Single recipient `weights = (1,)` receiving full `net_cents`.
   - Large integer amounts (e.g., `10**18` cents) where `float` arithmetic would lose precision, asserting exact integer equality and conservation invariants.
4. **Conservation invariants**:
   - Asserting `sum(result.shares_cents) == result.net_cents` and `result.fee_cents + sum(result.shares_cents) == gross_cents` across all test cases.
5. **Validation & error paths**:
   - `gross_cents < 0` raises `ValueError`.
   - `weights = ()` raises `ValueError`.
   - `weights` containing `0` or negative integers raises `ValueError`.
   - Invalid `tier` (e.g., raw string or unrecognized value) raises `ValueError`.
   - `SplitAllocation.model_validate(...)` with unexpected extra fields raises `pydantic.ValidationError`.
