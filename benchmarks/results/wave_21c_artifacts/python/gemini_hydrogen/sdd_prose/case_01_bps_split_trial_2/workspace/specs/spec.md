# Specification: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## Overview
The `bps_split` package provides deterministic, exact integer arithmetic for deducting basis-point (bps) platform fees from gross monetary amounts (in cents) and splitting the remaining net amount pro-rata across weighted recipients while strictly conserving every cent.

---

## Package Layout & Public Signatures

- `src/bps_split/contracts.py`
  - `class FeeTier(StrEnum)`:
    - `RETAIL = "retail"` (35 bps)
    - `PLUS = "plus"` (20 bps)
    - `PRIME = "prime"` (10 bps)
    - `SOVEREIGN = "sovereign"` (3 bps)
    - `INTERNAL = "internal"` (0 bps)
  - `class SplitAllocation(BaseModel)`:
    - `fee_cents: int`
    - `net_cents: int`
    - `shares_cents: tuple[int, ...]`
- `src/bps_split/allocator.py`
  - `def allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation`
- `tests/test_bps_split.py`
  - `pytest` unit test suite covering fee tiers, exact integer pro-rata splits, remainder distribution, conservation invariant, and invalid input handling.

---

## User Stories

### US-1: Tiered Basis-Point Fee Deduction
**As a** settlement engineer,
**I want** to deduct a basis-point fee from a gross cent amount according to a defined `FeeTier`,
**so that** platform fees are computed deterministically without floating-point rounding drift.

### US-2: Exact Pro-Rata Payout Splitting
**As a** treasury operator,
**I want** to split the net payout across positive integer weights with deterministic remainder distribution,
**so that** `fee_cents + sum(shares_cents) == gross_cents` always holds for every payout.

### US-3: Input Validation & Fault Reporting
**As a** downstream API consumer,
**I want** invalid gross amounts or invalid weight tuples to raise descriptive `ValueError` exceptions,
**so that** malformed settlement requests fail fast and are never silently misallocated.

---

## EARS Requirements

### REQ-1: Fee Tier Enumeration & Lookup
- **WHEN** `FeeTier` is referenced, **THE SYSTEM SHALL** expose `StrEnum` members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps), backed by a lookup mapping from `FeeTier` to integer basis points.

### REQ-2: Allocation Result Model
- **WHEN** `allocate_payout` succeeds, **THE SYSTEM SHALL** return a `SplitAllocation(BaseModel)` instance containing `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.

### REQ-3: Input Validation
- **WHEN** `allocate_payout` is called with `gross_cents < 0`, **THE SYSTEM SHALL** raise a descriptive `ValueError`.
- **WHEN** `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), **THE SYSTEM SHALL** raise a descriptive `ValueError`.
- **WHEN** `allocate_payout` is called with any weight `w <= 0` in `weights`, **THE SYSTEM SHALL** raise a descriptive `ValueError`.

### REQ-4: Exact Integer Fee Calculation
- **WHEN** `allocate_payout` computes the fee for a valid `gross_cents` and `tier`, **THE SYSTEM SHALL** use exact integer floor division `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` without using `float`.

### REQ-5: Exact Pro-Rata Split & Remainder Distribution
- **WHEN** `allocate_payout` distributes `net_cents` across `weights`, **THE SYSTEM SHALL** compute `total_weight = sum(weights)`, `base_i = (net_cents * weights[i]) // total_weight` for each index `i`, and `rem = net_cents - sum(base)`, adding `+1` cent to indices `0 .. rem - 1` so that `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`.

---

## Acceptance Scenarios

#### Scenario: Standard RETAIL fee and uneven pro-rata split
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` is called
- **THEN** `fee_cents == 35`, `net_cents == 9_965`, `shares_cents == (3322, 3322, 3321)`, and `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: INTERNAL zero-fee tier preserves full gross amount
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (3, 1)`
- **WHEN** `allocate_payout(1_000, FeeTier.INTERNAL, (3, 1))` is called
- **THEN** `fee_cents == 0`, `net_cents == 1_000`, and `shares_cents == (750, 250)`.

#### Scenario: Floor division on sub-10000 gross amount for PLUS, PRIME, and SOVEREIGN tiers
- **GIVEN** `gross_cents = 999` and `weights = (2, 3)`
- **WHEN** `allocate_payout` is called for `FeeTier.PLUS` (20 bps), `FeeTier.PRIME` (10 bps), and `FeeTier.SOVEREIGN` (3 bps)
- **THEN** `fee_cents` equals `(999 * tier_bps) // 10_000` (`1`, `0`, `0` respectively), `net_cents == gross_cents - fee_cents`, and `fee_cents + sum(shares_cents) == 999`.

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.RETAIL`, and `weights = (1, 2)`
- **WHEN** `allocate_payout(0, FeeTier.RETAIL, (1, 2))` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`.

#### Scenario: Negative gross amount rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.RETAIL`, and `weights = (1,)`
- **WHEN** `allocate_payout(-1, FeeTier.RETAIL, (1,))` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Empty weights rejected
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.PRIME`, and `weights = ()`
- **WHEN** `allocate_payout(100, FeeTier.PRIME, ())` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Non-positive weight rejected
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.PRIME`, and `weights = (2, 0)` or `(2, -1)`
- **WHEN** `allocate_payout(100, FeeTier.PRIME, weights)` is called
- **THEN** a `ValueError` is raised.
