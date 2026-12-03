# Specification: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Overview

The `bps_split` package provides deterministic, exact-integer basis-point (bps) fee deduction and weighted pro-rata payout allocation in integer cents for Python 3.14. It guarantees strict conservation of cents (`fee_cents + sum(shares_cents) == gross_cents`) without using floating-point arithmetic (`float`).

## 2. Package Layout & Exact Public API Signatures

### Package Structure

- `src/bps_split/contracts.py` — Domain enums and Pydantic data models.
- `src/bps_split/allocator.py` — Fee tier bps lookup table and payout allocation engine.
- `tests/test_bps_split.py` — `pytest` unit test suite covering normal flows, invariants, and edge cases.

### Exact Public Types and Signatures

#### `src/bps_split/contracts.py`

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

#### `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

### Basis-Point Schedule (Lookup Table)

| `FeeTier` Member | String Value | Fee Rate (bps) |
| :--- | :--- | :---: |
| `FeeTier.RETAIL` | `"retail"` | `35` |
| `FeeTier.PLUS` | `"plus"` | `20` |
| `FeeTier.PRIME` | `"prime"` | `10` |
| `FeeTier.SOVEREIGN` | `"sovereign"` | `3` |
| `FeeTier.INTERNAL` | `"internal"` | `0` |

---

## 3. Persona User Stories

- **US-1 (Fee Deduction):** As a settlement engineer, I want to deduct tier-based basis-point fees from a gross payout using exact integer arithmetic, so that rounding drift never causes ledger discrepancies.
- **US-2 (Pro-Rata Allocation):** As a treasury operations specialist, I want to split the net payout across multiple recipients according to positive integer weights with deterministic remainder distribution, so that every cent is accounted for and reproducible.
- **US-3 (Input Validation):** As a platform reliability engineer, I want invalid payout requests (negative gross amounts, empty weight tuples, or non-positive weights) to fail fast with a descriptive `ValueError`, so that malformed transactions cannot corrupt downstream accounting.
- **US-4 (Typed Contracts):** As an API consumer, I want strongly typed `FeeTier(StrEnum)` and `SplitAllocation(BaseModel)` contracts, so that payout inputs and outputs validate cleanly and serialize predictably.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling

- **REQ-001:** THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- **REQ-002:** THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-003:** THE SYSTEM SHALL map each `FeeTier` member to its integer basis-point rate (`35`, `20`, `10`, `3`, `0`) via a lookup table rather than an `if/elif` chain.

### 4.2 Input Validation

- **REQ-004:** WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a `ValueError` with a descriptive message.
- **REQ-005:** WHEN `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), THE SYSTEM SHALL raise a `ValueError` with a descriptive message.
- **REQ-006:** WHEN `allocate_payout` is called with any element `w <= 0` in `weights`, THE SYSTEM SHALL raise a `ValueError` with a descriptive message.

### 4.3 Exact Integer Fee & Pro-Rata Split Arithmetic

- **REQ-007:** WHEN `allocate_payout` is called with valid `gross_cents >= 0`, `tier`, and positive `weights`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-008:** WHEN computing recipient shares, THE SYSTEM SHALL calculate `total_weight = sum(weights)` and `base_i = (net_cents * weights[i]) // total_weight` for each index `i` in `0 .. len(weights) - 1` using exact integer arithmetic.
- **REQ-009:** WHEN `rem = net_cents - sum(base)` is greater than zero, THE SYSTEM SHALL add `+1` cent to each index `i` in `0 .. rem - 1` (`shares[i] = base[i] + (1 if i < rem else 0)`), and return `shares_cents` as a `tuple[int, ...]`.
- **REQ-010:** THE SYSTEM SHALL preserve exact cent conservation for every valid invocation such that `fee_cents + net_cents == gross_cents`, `sum(shares_cents) == net_cents`, `fee_cents + sum(shares_cents) == gross_cents`, and `len(shares_cents) == len(weights)`.

### 4.4 Verification

- **REQ-011:** THE SYSTEM SHALL include comprehensive `pytest` unit tests in `tests/test_bps_split.py` covering all `FeeTier` rates, remainder distribution, zero-cent payouts, single-recipient allocations, large integer amounts, and all `ValueError` rejection paths.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee deduction and even pro-rata split
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(100_000, FeeTier.RETAIL, (1, 1))` is called
- **THEN** `fee_cents` is `350`, `net_cents` is `99_650`, `shares_cents` is `(49_825, 49_825)`, and `fee_cents + sum(shares_cents) == 100_000`

#### Scenario: Deterministic remainder distribution to leading indices
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))` is called
- **THEN** `fee_cents` is `0`, `net_cents` is `100`, `base` is `[33, 33, 33]`, `rem` is `1`, `shares_cents` is `(34, 33, 33)`, and `fee_cents + sum(shares_cents) == 100`

#### Scenario: Multiple remainder cents distributed to indices `0 .. rem - 1`
- **GIVEN** `gross_cents = 101`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(101, FeeTier.INTERNAL, (1, 1, 1))` is called
- **THEN** `fee_cents` is `0`, `net_cents` is `101`, `rem` is `2`, `shares_cents` is `(34, 34, 33)`, and `fee_cents + sum(shares_cents) == 101`

#### Scenario: Unequal weights with non-zero fee tier (PLUS, PRIME, SOVEREIGN)
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.PLUS` (20 bps), and `weights = (1, 2, 3)`
- **WHEN** `allocate_payout(10_000, FeeTier.PLUS, (1, 2, 3))` is called
- **THEN** `fee_cents` is `20`, `net_cents` is `9_980`, `base` is `[1_663, 3_326, 4_990]`, `rem` is `1`, `shares_cents` is `(1_664, 3_326, 4_990)`, and `fee_cents + sum(shares_cents) == 10_000`

#### Scenario: Floor division of fractional basis-point fees
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (1,)`
- **WHEN** `allocate_payout(1_000, FeeTier.SOVEREIGN, (1,))` is called
- **THEN** `fee_cents` is `(1_000 * 3) // 10_000 == 0`, `net_cents` is `1_000`, and `shares_cents` is `(1_000,)`

#### Scenario: Zero gross payout
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PRIME` (10 bps), and `weights = (2, 3)`
- **WHEN** `allocate_payout(0, FeeTier.PRIME, (2, 3))` is called
- **THEN** `fee_cents` is `0`, `net_cents` is `0`, and `shares_cents` is `(0, 0)`

#### Scenario: Reject negative gross amount
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.RETAIL`, and `weights = (1,)`
- **WHEN** `allocate_payout(-1, FeeTier.RETAIL, (1,))` is called
- **THEN** THE SYSTEM SHALL raise `ValueError`

#### Scenario: Reject empty weights tuple
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = ()`
- **WHEN** `allocate_payout(1_000, FeeTier.RETAIL, ())` is called
- **THEN** THE SYSTEM SHALL raise `ValueError`

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (2, 0, 1)` or `weights = (2, -5, 1)`
- **WHEN** `allocate_payout` is called with either weight tuple
- **THEN** THE SYSTEM SHALL raise `ValueError`
