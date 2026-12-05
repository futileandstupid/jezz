# Specification: `bps_split` Payout Allocation Package

## Overview

The `bps_split` package provides deterministic, exact-integer basis-point (bps) fee deduction and weighted pro-rata payout allocation in cents. It targets Python 3.14, uses `enum.StrEnum` and `pydantic.BaseModel` for domain contracts, and guarantees strict conservation of monetary cents without floating-point arithmetic.

## Target Package Layout

- `src/bps_split/contracts.py`: Domain types `FeeTier` and `SplitAllocation`.
- `src/bps_split/allocator.py`: Fee and pro-rata split allocator `allocate_payout`.
- `tests/test_bps_split.py`: `pytest` unit tests covering normal flows, rounding/remainder distribution, and invalid input handling.

## Public Signatures & Contracts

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

## Persona User Stories

### Story 1: Tiered Fee Calculation
As a **settlement engine operator**, I want to deduct a basis-point fee from a gross cent amount according to a `FeeTier`, so that platform fees are computed deterministically with exact integer floor division.

### Story 2: Weighted Pro-Rata Split with Exact Conservation
As a **treasury accountant**, I want the net payout to be split across weighted recipients with any remainder cents distributed deterministically to the earliest indices, so that `fee_cents + sum(shares_cents) == gross_cents` always holds with zero cent drift.

### Story 3: Strict Input Validation
As a **backend integrator**, I want invalid gross amounts, empty weights, or non-positive weights to fail immediately with a descriptive `ValueError`, so that corrupted payout instructions never enter the ledger.

## EARS Requirements

1. **REQ-01 (Fee Tier Contracts)**: THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
2. **REQ-02 (Allocation Record Contract)**: THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
3. **REQ-03 (Gross Amount Validation)**: WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
4. **REQ-04 (Weights Validation)**: WHEN `allocate_payout` is called with an empty `weights` tuple or any element `w <= 0` in `weights`, THE SYSTEM SHALL raise a descriptive `ValueError`.
5. **REQ-05 (Exact Integer Fee & Net Calculation)**: WHEN `allocate_payout` is called with valid inputs, THE SYSTEM SHALL resolve `tier_bps` via a lookup table (no `if/elif` chain) and compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
6. **REQ-06 (Pro-Rata Split & Remainder Distribution)**: WHEN `allocate_payout` computes recipient shares, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) // sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to indices `0 .. rem - 1` so that `sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`.
7. **REQ-07 (Zero-Gross Boundary)**: WHEN `allocate_payout` is called with `gross_cents == 0` and valid `weights`, THE SYSTEM SHALL return `SplitAllocation(fee_cents=0, net_cents=0, shares_cents=(0, ...))` matching the length of `weights`.

## Acceptance Scenarios

#### Scenario: Retail tier fee and remainder distribution
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` is called
- **THEN** `fee_cents == 35`, `net_cents == 9_965`, `base = [3321, 3321, 3321]` with `rem = 2`, and `shares_cents == (3322, 3322, 3321)` such that `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Internal tier zero fee with exact weighted split
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (3, 7)`
- **WHEN** `allocate_payout(1_000, FeeTier.INTERNAL, (3, 7))` is called
- **THEN** `fee_cents == 0`, `net_cents == 1_000`, and `shares_cents == (300, 700)`.

#### Scenario: Sub-basis-point fee floors to zero
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (1,)`
- **WHEN** `allocate_payout(100, FeeTier.SOVEREIGN, (1,))` is called
- **THEN** `fee_cents == (100 * 3) // 10_000 == 0`, `net_cents == 100`, and `shares_cents == (100,)`.

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PRIME` (10 bps), and `weights = (2, 3)`
- **WHEN** `allocate_payout(0, FeeTier.PRIME, (2, 3))` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`.

#### Scenario: Negative gross amount rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.PLUS`, and `weights = (1, 2)`
- **WHEN** `allocate_payout(-1, FeeTier.PLUS, (1, 2))` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Empty weights tuple rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = ()`
- **WHEN** `allocate_payout(1_000, FeeTier.RETAIL, ())` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Non-positive weight rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (2, 0)` or `(2, -1)`
- **WHEN** `allocate_payout` is called with those weights
- **THEN** a `ValueError` is raised.
