# Specification: `bps_split`

## Overview

`bps_split` is a Python 3.14 package providing exact integer-cent basis-point fee calculation and pro-rata payout splitting. All monetary calculations use exact integer arithmetic to guarantee strict cent conservation (`fee_cents + sum(shares_cents) == gross_cents`) without floating-point rounding drift.

## Target Package Layout & Public Signatures

- `src/bps_split/__init__.py`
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

## User Stories

### US-1: Basis-Point Fee Calculation
As a treasury engineer, I want to compute platform fees in integer cents for a given `FeeTier`, so that fee deductions are deterministic and never suffer from floating-point precision loss.

### US-2: Exact Pro-Rata Payout Splitting
As a settlement service developer, I want to split net payout cents across weighted recipients with deterministic remainder distribution, so that every single cent of the gross amount is conserved.

### US-3: Input Validation & Contract Safety
As an API consumer, I want invalid gross amounts, empty weight tuples, and non-positive weights to be rejected with descriptive `ValueError` exceptions, so that corrupted allocations cannot enter downstream ledgers.

## EARS Requirements

### REQ-1: FeeTier Enumeration and Lookup
- WHEN a caller references `FeeTier`, THE SYSTEM SHALL provide a `StrEnum` with members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
- WHEN resolving basis points for a `FeeTier`, THE SYSTEM SHALL use a mapping/lookup table rather than `if/elif` chains.

### REQ-2: SplitAllocation Data Model
- WHEN `SplitAllocation` is instantiated, THE SYSTEM SHALL validate and store `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` as a `pydantic.BaseModel`.

### REQ-3: Input Validation in `allocate_payout`
- WHEN `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### REQ-4: Exact Fee & Net Computation
- WHEN `allocate_payout(gross_cents, tier, weights)` is called with valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic.

### REQ-5: Pro-Rata Split & Remainder Distribution
- WHEN splitting `net_cents` across `weights`, THE SYSTEM SHALL compute `total_weight = sum(weights)` and `base_i = (net_cents * weights[i]) // total_weight` for each index `i`.
- WHEN `rem = net_cents - sum(base)` is greater than zero, THE SYSTEM SHALL add `+1` cent to each index `0 .. rem - 1` so that `shares_cents` sums to `net_cents` and `fee_cents + sum(shares_cents) == gross_cents`.

## Acceptance Scenarios

#### Scenario: Standard fee calculation and even split
GIVEN `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` is `35`, `net_cents` is `9_965`, and `shares_cents` is `(4_983, 4_982)` with `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Zero gross amount
GIVEN `gross_cents = 0`, `tier = FeeTier.PRIME` (10 bps), and `weights = (2, 3)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` is `0`, `net_cents` is `0`, and `shares_cents` is `(0, 0)`.

#### Scenario: Internal tier with zero basis points and remainder distribution
GIVEN `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` is `0`, `net_cents` is `100`, and `shares_cents` is `(34, 33, 33)`.

#### Scenario: Sovereign and Plus tiers
GIVEN `gross_cents = 100_000`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (3, 1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` is `30`, `net_cents` is `99_970`, and `shares_cents` is `(74_978, 24_992)`.

#### Scenario: Negative gross_cents rejected
GIVEN `gross_cents = -1`, `tier = FeeTier.PLUS`, and `weights = (1,)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN a `ValueError` is raised.

#### Scenario: Empty weights rejected
GIVEN `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = ()`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN a `ValueError` is raised.

#### Scenario: Zero or negative weight rejected
GIVEN `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (2, 0)` or `(2, -1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN a `ValueError` is raised.
