# Specification: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package provides deterministic, exact integer-cent calculation of basis-point (bps) platform fees and weighted pro-rata payout splits across recipients. Targeting Python 3.14, all monetary calculations strictly avoid floating-point arithmetic so that total cents are conserved (`fee_cents + sum(shares_cents) == gross_cents`).

---

## 2. Package & Public API Specification

### 2.1 Module Layout

- `src/bps_split/__init__.py` — Package exports.
- `src/bps_split/contracts.py` — Domain enum and Pydantic data models.
- `src/bps_split/allocator.py` — Fee tier bps lookup table and payout allocation logic.
- `tests/test_bps_split.py` — `pytest` unit test suite covering normal flows and edge cases.

### 2.2 Public Types & Function Signatures

#### `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"       # 35 bps
    PLUS = "plus"           # 20 bps
    PRIME = "prime"         # 10 bps
    SOVEREIGN = "sovereign" # 3 bps
    INTERNAL = "internal"   # 0 bps


class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

#### `src/bps_split/allocator.py`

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
    ...
```

---

## 3. User Stories

### US-1: Calculate Tiered Basis-Point Fees Deterministically
**As a** payments engineer,
**I want** to compute basis-point fees for a given `FeeTier` using exact integer arithmetic,
**so that** fee deductions are reproducible, auditable, and free of floating-point rounding drift.

### US-2: Allocate Net Payouts Pro-Rata by Integer Weights
**As a** treasury operations lead,
**I want** to split the net payout across recipients according to positive integer weights with deterministic remainder distribution,
**so that** every cent of `gross_cents` is accounted for (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Reject Invalid Inputs Fail-Fast
**As a** backend service owner,
**I want** negative gross amounts, empty weight tuples, and non-positive weights to raise descriptive `ValueError` exceptions,
**so that** malformed payout requests never produce silent corruption or division-by-zero errors.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Enumeration & Basis-Point Lookup
- **REQ-1.1:** THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members: `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- **REQ-1.2:** THE SYSTEM SHALL map each `FeeTier` to its integer basis-point rate via a lookup table (`RETAIL: 35`, `PLUS: 20`, `PRIME: 10`, `SOVEREIGN: 3`, `INTERNAL: 0`) rather than an `if/elif` chain.

### REQ-2: Allocation Result Contract
- **REQ-2.1:** THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with exact fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-2.2:** WHEN unexpected keyword fields are supplied to `SplitAllocation`, THE SYSTEM SHALL reject them (`extra="forbid"`).

### REQ-3: Input Validation
- **REQ-3.1:** WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-3.2:** WHEN `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-3.3:** WHEN `allocate_payout` is called with any element `w <= 0` in `weights`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-3.4:** WHEN `allocate_payout` is called with an unsupported or unrecognized `tier`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### REQ-4: Exact Integer Fee & Net Calculation
- **REQ-4.1:** WHEN `allocate_payout` receives valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` using exact integer arithmetic (no `float`).
- **REQ-4.2:** WHEN `fee_cents` is computed, THE SYSTEM SHALL compute `net_cents = gross_cents - fee_cents`.

### REQ-5: Exact Pro-Rata Split & Remainder Conservation
- **REQ-5.1:** WHEN splitting `net_cents` across `weights`, THE SYSTEM SHALL compute `total_weight = sum(weights)` and `base_i = (net_cents * weights[i]) // total_weight` for each index `i` in `range(len(weights))` using exact integer arithmetic.
- **REQ-5.2:** WHEN `rem = net_cents - sum(base)` is non-zero, THE SYSTEM SHALL add `+1` cent to each index `i` in `0 .. rem - 1` (i.e., `share_i = base_i + (1 if i < rem else 0)`).
- **REQ-5.3:** WHEN `allocate_payout` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee the conservation invariant `fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)`.

### REQ-6: Verification
- **REQ-6.1:** THE SYSTEM SHALL include `tests/test_bps_split.py` using `pytest` to verify all five `FeeTier` rates, exact remainder distribution, zero-cent payouts, single-recipient payouts, large amounts, conservation invariants, and all `ValueError` rejection cases.

---

## 5. Acceptance Scenarios

#### Scenario: Standard RETAIL tier payout with remainder distribution
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` is called
- **THEN** `fee_cents` equals `(10_000 * 35) // 10_000 == 35`
- **AND** `net_cents` equals `9_965`
- **AND** `base` shares are `(3_321, 3_321, 3_321)` with `rem = 2`
- **AND** `shares_cents` equals `(3_322, 3_322, 3_321)`
- **AND** `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: All five FeeTier basis-point rates
- **GIVEN** `gross_cents = 100_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for each `FeeTier`
- **THEN** `RETAIL` yields `fee_cents = 350, net_cents = 99_650`
- **AND** `PLUS` yields `fee_cents = 200, net_cents = 99_800`
- **AND** `PRIME` yields `fee_cents = 100, net_cents = 99_900`
- **AND** `SOVEREIGN` yields `fee_cents = 30, net_cents = 99_970`
- **AND** `INTERNAL` yields `fee_cents = 0, net_cents = 100_000`.

#### Scenario: Asymmetric weights with exact remainder allocation to earliest indices
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 2, 4)` (sum = 7)
- **WHEN** `allocate_payout(100, FeeTier.INTERNAL, (1, 2, 4))` is called
- **THEN** `fee_cents` equals `0` and `net_cents` equals `100`
- **AND** `base` shares are `(14, 28, 57)` (sum = 99) with `rem = 1`
- **AND** `shares_cents` equals `(15, 28, 57)`
- **AND** `fee_cents + sum(shares_cents) == 100`.

#### Scenario: Zero gross_cents payout
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.RETAIL`, and `weights = (3, 7)`
- **WHEN** `allocate_payout(0, FeeTier.RETAIL, (3, 7))` is called
- **THEN** `fee_cents` equals `0`, `net_cents` equals `0`, and `shares_cents` equals `(0, 0)`.

#### Scenario: Small gross_cents where integer floor yields zero fee
- **GIVEN** `gross_cents = 250`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(250, FeeTier.RETAIL, (1, 1))` is called
- **THEN** `fee_cents` equals `(250 * 35) // 10_000 == 0`
- **AND** `net_cents` equals `250`
- **AND** `shares_cents` equals `(125, 125)`.

#### Scenario: Reject negative gross_cents
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.PLUS`, and `weights = (1,)`
- **WHEN** `allocate_payout(-1, FeeTier.PLUS, (1,))` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject empty weights
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PRIME`, and `weights = ()`
- **WHEN** `allocate_payout(1_000, FeeTier.PRIME, ())` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = (2, 0, 3)` or `(2, -1, 3)`
- **WHEN** `allocate_payout` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject unexpected fields on SplitAllocation
- **GIVEN** valid fields plus an extra unknown field `currency="USD"`
- **WHEN** `SplitAllocation(fee_cents=0, net_cents=100, shares_cents=(100,), currency="USD")` is constructed
- **THEN** Pydantic raises a `ValidationError`.
