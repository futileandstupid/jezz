# Specification: bps_split

## Overview

The `bps_split` package provides deterministic, exact-integer basis-point (bps) fee deduction and weighted pro-rata payout allocation in Python 3.14. All monetary calculations use integer arithmetic in cents so that total cents are strictly conserved without floating-point rounding drift.

## Package & Module Structure

- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

## Exact Public Signatures

### `src/bps_split/contracts.py`

```python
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

Tier basis-point mapping:
- `FeeTier.RETAIL`: `35` bps
- `FeeTier.PLUS`: `20` bps
- `FeeTier.PRIME`: `10` bps
- `FeeTier.SOVEREIGN`: `3` bps
- `FeeTier.INTERNAL`: `0` bps

### `src/bps_split/allocator.py`

```python
def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

## Persona User Stories

1. **As a treasury engineer**, I want to deduct a tier-based basis-point fee from a gross cent amount using exact integer floor division, so that fee calculations never suffer from floating-point precision errors.
2. **As a payout orchestrator**, I want to split the net payout across weighted recipients and distribute any remainder cents deterministically to the leading indices, so that `fee_cents + sum(shares_cents) == gross_cents` always holds.
3. **As a platform maintainer**, I want invalid inputs (negative gross amounts, empty weights, or non-positive weights) to fail fast with a descriptive `ValueError`, so that malformed payout requests never produce corrupt allocations.

## EARS Requirements

- **REQ-1 (Fee Tier Definition):** THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
- **REQ-2 (Allocation Contract):** THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with integer fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-3 (Gross Amount Validation):** WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4 (Weights Validation):** WHEN `allocate_payout` is called with an empty `weights` tuple or any `weight <= 0` in `weights`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5 (Exact Fee & Net Computation):** WHEN valid inputs are provided to `allocate_payout`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-6 (Pro-Rata & Remainder Distribution):** WHEN distributing `net_cents` across `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) // sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to indices `0 .. rem - 1` so that `fee_cents + sum(shares_cents) == gross_cents`.

## Acceptance Scenarios

#### Scenario: Standard retail fee and weighted split with remainder
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents` is `35`, `net_cents` is `9_965`, `rem` is `2`, `shares_cents` is `(3322, 3322, 3321)`, and `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Internal tier with zero fee and exact proportional split
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (3, 7)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents` is `0`, `net_cents` is `1_000`, and `shares_cents` is `(300, 700)`.

#### Scenario: Zero gross cents
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PRIME` (10 bps), and `weights = (2, 3)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents` is `0`, `net_cents` is `0`, and `shares_cents` is `(0, 0)`.

#### Scenario: All fee tiers map to expected basis points
- **GIVEN** `gross_cents = 10_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for `RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, and `INTERNAL`
- **THEN** `fee_cents` equals `35`, `20`, `10`, `3`, and `0` respectively, and `shares_cents` equals `(10_000 - fee_cents,)`.

#### Scenario: Negative gross cents rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.PLUS`, and `weights = (1, 2)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `ValueError` is raised.

#### Scenario: Empty weights rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = ()`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `ValueError` is raised.

#### Scenario: Non-positive weight rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (2, 0)` or `(2, -1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `ValueError` is raised.
