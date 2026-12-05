# Specification: `bps_split` — Exact Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Overview

The `bps_split` package provides deterministic, exact-integer financial fee deduction and pro-rata payout allocation in Python 3.14. It eliminates floating-point rounding drift by using pure integer arithmetic (`//`) and strict cent conservation (`fee_cents + sum(shares_cents) == gross_cents`).

### Package Layout
- `src/bps_split/contracts.py` — Domain data models and fee-tier enumerations.
- `src/bps_split/allocator.py` — Fee calculation and pro-rata payout allocation logic.
- `tests/test_bps_split.py` — Unit tests covering normal flows, remainder distribution, conservation invariants, and invalid-input rejection.

---

## 2. Public API & Exact Signatures

### `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel

class FeeTier(StrEnum):
    RETAIL = "retail"       # 35 bps
    PLUS = "plus"           # 20 bps
    PRIME = "prime"         # 10 bps
    SOVEREIGN = "sovereign" # 3 bps
    INTERNAL = "internal"   # 0 bps

class SplitAllocation(BaseModel):
    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

### `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

---

## 3. User Stories

### US-1: Tiered Basis-Point Fee Calculation
**As a** settlement engine operator,
**I want** to deduct a basis-point fee from a gross cent amount based on a configured `FeeTier`,
**so that** platform fees are computed deterministically with zero floating-point rounding error.

### US-2: Exact Pro-Rata Payout Splitting with Remainder Conservation
**As a** treasury disbursement service,
**I want** to split the net payout across positive integer weights and distribute any undivided remainder cents deterministically,
**so that** every single cent of `gross_cents` is accounted for (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Fail-Fast Input Validation
**As a** downstream financial integrator,
**I want** invalid inputs (negative gross amounts, empty weight tuples, or non-positive weights) to raise descriptive `ValueError` exceptions immediately,
**so that** corrupted or malformed settlement requests never silently produce invalid allocations.

---

## 4. Functional Requirements (EARS)

- **REQ-1 (Fee Tier Mapping):** WHEN a `FeeTier` value is resolved for fee calculation, THE SYSTEM SHALL map `FeeTier.RETAIL` (`"retail"`) to `35` bps, `FeeTier.PLUS` (`"plus"`) to `20` bps, `FeeTier.PRIME` (`"prime"`) to `10` bps, `FeeTier.SOVEREIGN` (`"sovereign"`) to `3` bps, and `FeeTier.INTERNAL` (`"internal"`) to `0` bps via a lookup table.
- **REQ-2 (Gross Amount Validation):** WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError` without performing any allocation.
- **REQ-3 (Empty Weights Validation):** WHEN `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4 (Non-Positive Weight Validation):** WHEN `allocate_payout` is called with any element `w <= 0` in `weights`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5 (Exact Fee & Net Computation):** WHEN valid inputs are provided to `allocate_payout`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float` operations.
- **REQ-6 (Pro-Rata Base Share & Remainder Distribution):** WHEN splitting `net_cents` across `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) // sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to indices `0 .. rem - 1` so that `shares_cents[i] = base_i + (1 if i < rem else 0)`.
- **REQ-7 (Cent Conservation Invariant):** WHEN `allocate_payout` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee `sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`.
- **REQ-8 (Structured Output Contract):** WHEN `allocate_payout` completes, THE SYSTEM SHALL return a `SplitAllocation` (`pydantic.BaseModel`) containing `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.

---

## 5. Acceptance Scenarios

#### Scenario: Standard retail fee and even pro-rata split
GIVEN `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` equals `35`, `net_cents` equals `9_965`, `shares_cents` equals `(4_983, 4_982)`, and `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Remainder distribution across multiple unequal weights
GIVEN `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` equals `0`, `net_cents` equals `100`, `rem` equals `1`, `shares_cents` equals `(34, 33, 33)`, and `sum(shares_cents) == 100`.

#### Scenario: Zero gross cents boundary
GIVEN `gross_cents = 0`, `tier = FeeTier.PLUS` (20 bps), and `weights = (2, 3)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` equals `0`, `net_cents` equals `0`, and `shares_cents` equals `(0, 0)`.

#### Scenario: Tier fee rates across all FeeTier variants
GIVEN `gross_cents = 100_000` and `weights = (1,)`
WHEN `allocate_payout` is called for each `FeeTier` (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`)
THEN `fee_cents` equals `350`, `200`, `100`, `30`, and `0` respectively, and `shares_cents[0] == 100_000 - fee_cents`.

#### Scenario: Reject negative gross cents
GIVEN `gross_cents = -1`, `tier = FeeTier.PRIME`, and `weights = (1, 2)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN a `ValueError` is raised.

#### Scenario: Reject empty weights
GIVEN `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = ()`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN a `ValueError` is raised.

#### Scenario: Reject zero or negative weight
GIVEN `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (5, 0)` or `(5, -2)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN a `ValueError` is raised.
