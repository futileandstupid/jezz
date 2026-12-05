# Specification: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Overview & Scope

The `bps_split` package provides deterministic, exact integer-arithmetic payout allocation in integer cents. Given a non-negative gross payout in cents, a basis-point fee tier (`FeeTier`), and a non-empty tuple of positive integer recipient weights, the system deducts the tier fee using floor integer division and distributes the remaining net cents across recipients pro rata with deterministic `+1` cent remainder assignment to the earliest indices. Total cents are strictly conserved (`fee_cents + sum(shares_cents) == gross_cents`) without using floating-point arithmetic.

### Package Layout & Exact Public Surface

- `src/bps_split/contracts.py`
  - `class FeeTier(StrEnum)`
    - `RETAIL = "retail"` (35 bps)
    - `PLUS = "plus"` (20 bps)
    - `PRIME = "prime"` (10 bps)
    - `SOVEREIGN = "sovereign"` (3 bps)
    - `INTERNAL = "internal"` (0 bps)
  - `class SplitAllocation(BaseModel)`
    - `fee_cents: int`
    - `net_cents: int`
    - `shares_cents: tuple[int, ...]`
- `src/bps_split/allocator.py`
  - `def allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation`
- `tests/test_bps_split.py`
  - `pytest` unit test suite verifying normal flows, tier basis-point rates, remainder distribution, strict cent conservation, data contract validation, and error handling.

---

## 2. Persona User Stories

### US-1: Fee Tier & Allocation Contract Definition
As a **settlement platform engineer**, I want strongly typed `FeeTier` and `SplitAllocation` contracts defined with `enum.StrEnum` and `pydantic.BaseModel`, so that payout tiers and split results are self-documenting, type-safe on Python 3.14, and reject unexpected or malformed fields.

### US-2: Exact Basis-Point Fee Calculation
As a **treasury operations analyst**, I want platform fees deducted from gross payout cents using exact integer basis-point arithmetic (`(gross_cents * tier_bps) // 10_000`), so that no floating-point rounding drift ever occurs in financial ledgers.

### US-3: Deterministic Pro-Rata Split with Strict Cent Conservation
As a **payout reconciliation engineer**, I want net payout cents split across weighted recipients via integer floor division with any remainder distributed as `+1` cent to indices `0 .. rem - 1`, so that `fee_cents + sum(shares_cents) == gross_cents` holds identically for every valid payout.

### US-4: Defensive Input Validation
As an **API gateway maintainer**, I want invalid payout parameters (negative gross cents, empty weights, or non-positive weights) to raise descriptive `ValueError` exceptions immediately, so that corrupted or zero-denominator payout requests never propagate downstream.

### US-5: Automated Verification
As a **release engineer**, I want comprehensive `pytest` unit tests in `tests/test_bps_split.py`, so that every fee tier, remainder edge case, conservation invariant, and validation error is verified automatically.

---

## 3. EARS Functional & Non-Functional Requirements

### 3.1 Data Contracts (`src/bps_split/contracts.py`)
- **REQ-001**: THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- **REQ-002**: THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with exact typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-003**: WHEN unexpected or malformed fields are supplied to `SplitAllocation` (e.g., during JSON/dict deserialization), THE SYSTEM SHALL reject the input with a Pydantic `ValidationError` (configured with `extra="forbid"`).

### 3.2 Basis-Point Tier Mapping (`src/bps_split/allocator.py`)
- **REQ-004**: THE SYSTEM SHALL map each `FeeTier` to its integer basis-point rate via a cohesive lookup table (without long `if/elif` chains): `RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, and `INTERNAL -> 0`.
- **REQ-005**: WHEN an unsupported or invalid `tier` is passed to `allocate_payout`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 3.3 Input Validation (`src/bps_split/allocator.py`)
- **REQ-006**: WHEN `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-007**: WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-008**: WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 3.4 Exact Integer Arithmetic & Allocation (`src/bps_split/allocator.py`)
- **REQ-009**: THE SYSTEM SHALL implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` using exclusively exact integer arithmetic (`int`) and SHALL NOT use `float` anywhere in fee or share computation.
- **REQ-010**: WHEN valid inputs are provided, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents`.
- **REQ-011**: WHEN valid inputs are provided, THE SYSTEM SHALL compute `total_weight = sum(weights)` and base shares `base_i = (net_cents * weights[i]) // total_weight` for each index `i` in `0 .. len(weights) - 1`.
- **REQ-012**: WHEN `rem = net_cents - sum(base)` is non-zero, THE SYSTEM SHALL distribute `rem` as `+1` cent to each index `i` in `0 .. rem - 1`, yielding `shares_cents = tuple(base_i + (1 if i < rem else 0) for i, base_i in enumerate(base))`.
- **REQ-013**: FOR EVERY valid invocation of `allocate_payout`, THE SYSTEM SHALL strictly preserve the invariants `sum(shares_cents) == net_cents`, `fee_cents + net_cents == gross_cents`, `fee_cents + sum(shares_cents) == gross_cents`, and `len(shares_cents) == len(weights)`.

### 3.5 Type Safety, Python 3.14 & Verification
- **REQ-014**: THE SYSTEM SHALL target Python 3.14 and provide explicit type annotations on all functions, methods, and module constants.
- **REQ-015**: THE SYSTEM SHALL include `pytest` unit tests in `tests/test_bps_split.py` covering all five `FeeTier` rates, exact division, remainder distribution, zero gross payout, single-recipient payout, large integer payouts, cent conservation invariants, contract validation, and all invalid-input `ValueError` paths.

---

## 4. Exact Public API Signatures

```python
# src/bps_split/contracts.py
from enum import StrEnum
from pydantic import BaseModel

class FeeTier(StrEnum):
    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"

class SplitAllocation(BaseModel):
    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

```python
# src/bps_split/allocator.py
from bps_split.contracts import FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee deduction and even pro-rata split
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(100_000, FeeTier.RETAIL, (1, 1))` is called
- **THEN** `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (49_825, 49_825)`, and `fee_cents + sum(shares_cents) == 100_000`

#### Scenario: Deterministic +1 cent remainder distribution to earliest indices
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))` is called
- **THEN** `fee_cents == 0`, `net_cents == 100`, base shares are `(33, 33, 33)` with `rem = 1`, `shares_cents == (34, 33, 33)`, and `fee_cents + sum(shares_cents) == 100`

#### Scenario: Multi-cent remainder distribution across weighted recipients
- **GIVEN** `gross_cents = 101`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(101, FeeTier.INTERNAL, (1, 1, 1))` is called
- **THEN** `fee_cents == 0`, `net_cents == 101`, base shares are `(33, 33, 33)` with `rem = 2`, `shares_cents == (34, 34, 33)`, and `fee_cents + sum(shares_cents) == 101`

#### Scenario: Basis-point floor division across all five fee tiers
- **GIVEN** `gross_cents = 123_456` and `weights = (2, 3, 5)`
- **WHEN** `allocate_payout` is invoked for each `FeeTier` (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`)
- **THEN** `fee_cents` equals `(123_456 * bps) // 10_000` (432, 246, 123, 37, and 0 respectively), `net_cents == 123_456 - fee_cents`, and `fee_cents + sum(shares_cents) == 123_456` for every tier

#### Scenario: Zero gross payout
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.RETAIL`, and `weights = (3, 7)`
- **WHEN** `allocate_payout(0, FeeTier.RETAIL, (3, 7))` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`

#### Scenario: Reject negative gross cents
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.PRIME`, and `weights = (1,)`
- **WHEN** `allocate_payout(-1, FeeTier.PRIME, (1,))` is called
- **THEN** the system raises a descriptive `ValueError`

#### Scenario: Reject empty weights tuple
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PLUS`, and `weights = ()`
- **WHEN** `allocate_payout(1_000, FeeTier.PLUS, ())` is called
- **THEN** the system raises a descriptive `ValueError`

#### Scenario: Reject zero or negative recipient weight
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = (2, 0, 3)` or `weights = (2, -1)`
- **WHEN** `allocate_payout` is called
- **THEN** the system raises a descriptive `ValueError`

#### Scenario: Reject unexpected fields on SplitAllocation
- **GIVEN** a JSON or dict payload containing an undeclared key such as `{"fee_cents": 0, "net_cents": 10, "shares_cents": [10], "extra_field": 1}`
- **WHEN** `SplitAllocation.model_validate(payload)` is called
- **THEN** Pydantic raises `ValidationError`
