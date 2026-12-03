# Specification: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package provides deterministic, exact-integer financial fee deduction and pro-rata payout splitting for multi-party distributions. All monetary calculations are performed in integer cents using floor division and deterministic remainder distribution so that total cents are strictly conserved without floating-point rounding drift.

## 2. Package & Public Interface Signatures

Target runtime: Python 3.14.

### 2.1 `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel


class FeeTier(StrEnum):
    RETAIL = "retail"        # 35 bps
    PLUS = "plus"            # 20 bps
    PRIME = "prime"          # 10 bps
    SOVEREIGN = "sovereign"  # 3 bps
    INTERNAL = "internal"    # 0 bps


class SplitAllocation(BaseModel):
    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

### 2.2 `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

### 2.3 `tests/test_bps_split.py`

Comprehensive `pytest` unit test suite verifying all fee tiers, pro-rata splits, remainder distribution, zero-gross edge cases, cent conservation invariants, and `ValueError` rejection paths.

## 3. User Stories

- **US-1 (Platform Finance Engineer):** As a platform finance engineer, I want to deduct basis-point tier fees using exact integer arithmetic, so that no fractional-cent rounding errors or floating-point drift occur in ledger settlements.
- **US-2 (Payout Operations):** As a payout operations specialist, I want net proceeds split pro-rata across weighted recipients with deterministic `+1` cent remainder allocation to leading indices, so that `fee_cents + sum(shares_cents)` always equals `gross_cents`.
- **US-3 (API Consumer / Integrator):** As an API integrator, I want invalid inputs such as negative gross amounts, empty weight tuples, or non-positive weights to fail fast with a descriptive `ValueError`, so that malformed settlement requests never produce corrupt allocations.

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN resolving a `FeeTier` (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`), THE SYSTEM SHALL map each tier via a lookup table to its exact basis-point rate (`35`, `20`, `10`, `3`, `0` bps respectively).
- **REQ-2 (Gross Amount Validation):** WHEN `gross_cents < 0` is passed to `allocate_payout`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-3 (Weights Validation):** WHEN `weights` is empty or contains any element `<= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4 (Exact Integer Fee & Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-5 (Pro-Rata Base & Remainder Distribution):** WHEN splitting `net_cents` across `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) // sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to indices `0` through `rem - 1`.
- **REQ-6 (Strict Cent Conservation):** WHEN `allocate_payout` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`.

## 5. Acceptance Scenarios

#### Scenario: Standard fee deduction and even split
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (49_825, 49_825)`, and `fee_cents + sum(shares_cents) == 100_000`

#### Scenario: Pro-rata split with remainder distribution to leading indices
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 10_000`, base shares are `(3_333, 3_333, 3_333)` with `rem = 1`, `shares_cents == (3_334, 3_333, 3_333)`, and `fee_cents + sum(shares_cents) == 10_000`

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PLUS` (20 bps), and `weights = (3, 7)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`

#### Scenario: All fee tiers apply exact basis points
- **GIVEN** `gross_cents = 10_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for each `FeeTier` (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`)
- **THEN** `fee_cents` equals `35`, `20`, `10`, `3`, and `0` respectively

#### Scenario: Negative gross_cents rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.PRIME`, and `weights = (1, 2)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** the call raises `ValueError`

#### Scenario: Empty weights rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = ()`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** the call raises `ValueError`

#### Scenario: Zero or negative weight rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (2, 0, 1)` or `weights = (2, -1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** the call raises `ValueError`
