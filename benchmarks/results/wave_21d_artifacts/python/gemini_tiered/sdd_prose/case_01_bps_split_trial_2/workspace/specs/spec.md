# Specification: `bps_split` Payout Allocation Package

## 1. Overview

The `bps_split` package provides deterministic, exact integer-arithmetic basis-point (bps) fee deduction and weighted pro-rata payout allocation in integer cents. It targets Python 3.14, models domain contracts using `enum.StrEnum` and `pydantic.BaseModel`, and guarantees strict cent conservation without floating-point arithmetic.

## 2. Package Layout & Exact Public Interfaces

### 2.1 Package & Module Paths
- `src/bps_split/__init__.py`
- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

### 2.2 Public Types (`src/bps_split/contracts.py`)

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

### 2.3 Public Functions (`src/bps_split/allocator.py`)

```python
from bps_split.contracts import FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation: ...
```

## 3. User Stories

### US-1: Fee Tier Definition and Lookup
As a payments engineer, I want strongly typed fee tiers with exact basis-point rates, so that payout fee deductions are consistent, self-documenting, and free of magic strings or floating-point rounding drift.

### US-2: Exact Pro-Rata Payout Splitting
As a treasury operations analyst, I want gross payouts to have tier fees deducted and the net amount split across weighted recipients using exact integer arithmetic with deterministic remainder distribution, so that every cent is conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Defensive Input Validation
As a platform integrator, I want invalid payout amounts or invalid recipient weights to fail immediately with a descriptive `ValueError`, so that malformed requests never produce corrupted financial allocations.

### US-4: Automated Verification
As a release engineer, I want comprehensive `pytest` unit tests covering all fee tiers, remainder distribution, edge cases, and invalid input rejections, so that regressions in financial math are caught before deployment.

## 4. Requirements (EARS)

### REQ-1: Domain Contracts
- THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members: `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
- THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with exact typed fields: `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- THE SYSTEM SHALL configure `SplitAllocation` to reject unexpected extra fields (`extra="forbid"`).

### REQ-2: Fee Tier Lookup
- THE SYSTEM SHALL resolve each `FeeTier` to its integer basis-point rate (`35`, `20`, `10`, `3`, `0`) via a dedicated lookup mapping rather than an `if/elif` chain.
- WHEN an unsupported or invalid `tier` is supplied to `allocate_payout`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### REQ-3: Input Validation
- WHEN `gross_cents < 0` is supplied to `allocate_payout`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### REQ-4: Exact Integer Fee Calculation
- WHEN valid inputs are provided to `allocate_payout`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` using exact integer arithmetic without `float`.
- WHEN `fee_cents` has been computed, THE SYSTEM SHALL compute `net_cents = gross_cents - fee_cents`.

### REQ-5: Exact Pro-Rata Allocation & Remainder Distribution
- WHEN distributing `net_cents` across `weights`, THE SYSTEM SHALL compute each recipient's base share as `base_i = (net_cents * weights[i]) // sum(weights)` using exact integer arithmetic.
- WHEN `rem = net_cents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each index `i` in `0 .. rem - 1`.
- THE SYSTEM SHALL ensure `len(shares_cents) == len(weights)`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents` for all valid inputs.
- THE SYSTEM SHALL return a `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)` instance.

### REQ-6: Verification Suite
- THE SYSTEM SHALL provide `pytest` unit tests in `tests/test_bps_split.py` covering all five `FeeTier` rates, zero gross payouts, exact divisible splits, non-zero remainder distribution, single-recipient splits, cent conservation invariants, and all `ValueError` rejection conditions.

## 5. Acceptance Scenarios

#### Scenario: Standard Retail Fee Deduction with Remainder Distribution
- GIVEN `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- WHEN `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` is called
- THEN `fee_cents == 35`
- AND `net_cents == 9_965`
- AND base shares are `(3_321, 3_321, 3_321)` with `rem == 2`
- AND `shares_cents == (3_322, 3_322, 3_321)`
- AND `fee_cents + sum(shares_cents) == 10_000`

#### Scenario: Tier Rate Accuracy Across All Fee Tiers
- GIVEN `gross_cents = 100_000` and `weights = (1,)`
- WHEN `allocate_payout` is called for each `FeeTier`
- THEN `FeeTier.RETAIL` produces `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (99_650,)`
- AND `FeeTier.PLUS` produces `fee_cents == 200`, `net_cents == 99_800`, `shares_cents == (99_800,)`
- AND `FeeTier.PRIME` produces `fee_cents == 100`, `net_cents == 99_900`, `shares_cents == (99_900,)`
- AND `FeeTier.SOVEREIGN` produces `fee_cents == 30`, `net_cents == 99_970`, `shares_cents == (99_970,)`
- AND `FeeTier.INTERNAL` produces `fee_cents == 0`, `net_cents == 100_000`, `shares_cents == (100_000,)`

#### Scenario: Asymmetric Weights with Exact Remainder Allocation
- GIVEN `gross_cents = 1_000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 2, 4)`
- WHEN `allocate_payout(1_000, FeeTier.INTERNAL, (1, 2, 4))` is called
- THEN `fee_cents == 0` and `net_cents == 1_000`
- AND base shares are `(142, 285, 571)` summing to `998` with `rem == 2`
- AND `+1` cent is added to indices `0` and `1`, yielding `shares_cents == (143, 286, 571)`
- AND `fee_cents + sum(shares_cents) == 1_000`

#### Scenario: Zero Gross Payout
- GIVEN `gross_cents = 0`, `tier = FeeTier.RETAIL`, and `weights = (2, 3)`
- WHEN `allocate_payout(0, FeeTier.RETAIL, (2, 3))` is called
- THEN `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`

#### Scenario: Reject Negative Gross Payout
- GIVEN `gross_cents = -1`, `tier = FeeTier.PLUS`, and `weights = (1, 1)`
- WHEN `allocate_payout(-1, FeeTier.PLUS, (1, 1))` is called
- THEN a `ValueError` is raised with a descriptive message

#### Scenario: Reject Empty Weights
- GIVEN `gross_cents = 1_000`, `tier = FeeTier.PRIME`, and `weights = ()`
- WHEN `allocate_payout(1_000, FeeTier.PRIME, ())` is called
- THEN a `ValueError` is raised with a descriptive message

#### Scenario: Reject Non-Positive Weight
- GIVEN `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = (5, 0, 2)` or `weights = (5, -1)`
- WHEN `allocate_payout` is called
- THEN a `ValueError` is raised with a descriptive message
