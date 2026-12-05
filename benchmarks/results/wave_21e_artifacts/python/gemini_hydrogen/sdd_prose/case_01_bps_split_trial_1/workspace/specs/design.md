# Design Document: `bps_split` — Exact Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Architecture & Module Layout

The `bps_split` package targets **Python 3.14** and uses `pydantic` (`BaseModel`) and standard-library `enum.StrEnum` with pure integer arithmetic (`//`) to guarantee deterministic, cent-conserving fee deductions and pro-rata splits.

### Package Structure

- `src/bps_split/__init__.py` — Package marker (may re-export public symbols `FeeTier`, `SplitAllocation`, and `allocate_payout`).
- `src/bps_split/contracts.py` — Domain data models (`SplitAllocation`) and fee-tier enumeration (`FeeTier`).
- `src/bps_split/allocator.py` — Fee-tier basis-point lookup table, input validation, fee computation, and pro-rata allocation logic (`allocate_payout`).
- `tests/test_bps_split.py` — `pytest` unit test suite covering normal flows, boundary conditions, remainder distribution, conservation invariants, and invalid-input rejection.

### Design Principles

- **Zero Floating-Point Arithmetic:** All monetary computations use exact Python `int` multiplication and floor division (`//`). `float` is never used.
- **Table-Driven Dispatch:** `FeeTier` to basis-point resolution uses a module-level dictionary lookup (`_TIER_BPS`) rather than `if/elif` chains.
- **Fail-Fast Validation:** Invalid arguments raise descriptive `ValueError` exceptions before any arithmetic is performed.
- **Strict Cent Conservation:** `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents` hold for all valid inputs.

---

## 2. Public Types, Enums, and Function Signatures

### `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    """Supported platform fee tiers expressed as string identifiers."""

    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    """Result of fee deduction and pro-rata payout allocation in integer cents."""

    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

- `FeeTier` inherits from `enum.StrEnum`, preserving exact string values (`"retail"`, `"plus"`, `"prime"`, `"sovereign"`, `"internal"`).
- `SplitAllocation` inherits from `pydantic.BaseModel` with `extra="forbid"` to reject unexpected fields, exposing `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.

### `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation

_BPS_DENOMINATOR: int = 10_000

_TIER_BPS: dict[FeeTier, int] = {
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

## 3. Algorithms & Data Flow

### Step 1: Input Validation

`allocate_payout` validates all inputs up front in a single sequential pass before performing any calculation:

1. **Gross amount check (REQ-2):** If `gross_cents < 0`, raise `ValueError`.
2. **Non-empty weights check (REQ-3):** If `len(weights) == 0`, raise `ValueError`.
3. **Positive weights check (REQ-4):** If any `w <= 0` in `weights`, raise `ValueError`.
4. **Tier lookup (REQ-1):** Resolve `tier_bps = _TIER_BPS.get(tier)`. If `tier_bps is None`, raise `ValueError`.

### Step 2: Exact Fee & Net Computation (REQ-5)

Using `_BPS_DENOMINATOR = 10_000` (since 1 basis point = 1 / 10,000):

```python
fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR
net_cents = gross_cents - fee_cents
```

- Because `0 <= tier_bps <= 35 < 10_000` and `gross_cents >= 0`, we always have `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.
- `fee_cents + net_cents == gross_cents` holds identically.

### Step 3: Pro-Rata Base Share & Remainder Distribution (REQ-6, REQ-7)

Let $n = \text{len}(\text{weights})$ and $W = \sum_{i=0}^{n-1} \text{weights}[i]$ (guaranteed $W \ge n \ge 1$):

1. Compute floor-divided base shares:
   ```python
   total_weight = sum(weights)
   base_shares = [(net_cents * w) // total_weight for w in weights]
   ```
2. Compute the undistributed remainder:
   ```python
   rem = net_cents - sum(base_shares)
   ```
   Because each term satisfies $\frac{\text{net\_cents} \cdot w}{W} - 1 < \left\lfloor \frac{\text{net\_cents} \cdot w}{W} \right\rfloor \le \frac{\text{net\_cents} \cdot w}{W}$, summing over all $n$ indices guarantees $0 \le \text{rem} < n$.
3. Distribute `+1` cent deterministically to the first `rem` indices (`0 <= i < rem`):
   ```python
   shares_cents = tuple(
       base + (1 if i < rem else 0)
       for i, base in enumerate(base_shares)
   )
   ```
4. Conservation invariant:
   - $\sum_{i=0}^{n-1} \text{shares\_cents}[i] = \sum_{i=0}^{n-1} \text{base\_shares}[i] + \text{rem} = \text{net\_cents}$
   - $\text{fee\_cents} + \sum_{i=0}^{n-1} \text{shares\_cents}[i] = \text{fee\_cents} + \text{net\_cents} = \text{gross\_cents}$

### Step 4: Return Structured Result (REQ-8)

Return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

---

## 4. Error-Handling Behavior

All validation failures raise `ValueError` with a clear diagnostic message; no exceptions are caught or suppressed.

| Condition | Exception | Message Pattern |
| --- | --- | --- |
| `gross_cents < 0` | `ValueError` | `f"gross_cents must be non-negative, got {gross_cents}"` |
| `len(weights) == 0` | `ValueError` | `"weights must not be empty"` |
| `any(w <= 0 for w in weights)` | `ValueError` | `"all weights must be positive integers (> 0)"` |
| `tier not in _TIER_BPS` | `ValueError` | `f"unsupported fee tier: {tier!r}"` |

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

Unit tests in `tests/test_bps_split.py` will verify:

1. **Standard retail & even split:** `allocate_payout(10_000, FeeTier.RETAIL, (1, 1))` produces `fee_cents=35`, `net_cents=9_965`, `shares_cents=(4_983, 4_982)`, and `fee_cents + sum(shares_cents) == 10_000`.
2. **Remainder distribution:** `allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))` produces `fee_cents=0`, `net_cents=100`, `shares_cents=(34, 33, 33)`.
3. **Zero gross boundary:** `allocate_payout(0, FeeTier.PLUS, (2, 3))` produces `fee_cents=0`, `net_cents=0`, `shares_cents=(0, 0)`.
4. **All `FeeTier` rates:** `gross_cents=100_000`, `weights=(1,)` yields `fee_cents` of `350`, `200`, `100`, `30`, and `0` for `RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, and `INTERNAL` respectively.
5. **Invalid inputs:** `gross_cents=-1`, `weights=()`, `weights=(5, 0)`, and `weights=(5, -2)` each raise `ValueError`.
6. **Conservation invariant:** Across varied gross amounts, tiers, and unequal weight tuples, `sum(result.shares_cents) == result.net_cents` and `result.fee_cents + sum(result.shares_cents) == gross_cents`.
