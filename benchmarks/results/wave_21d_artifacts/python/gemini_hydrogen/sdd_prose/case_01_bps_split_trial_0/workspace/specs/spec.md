# Specification: bps_split

## Overview

The `bps_split` package provides deterministic, exact-integer basis-point (bps) fee deduction and pro-rata payout allocation across weighted recipients. All monetary calculations use exact integer arithmetic in cents so that total cents are strictly conserved without floating-point rounding drift.

## Target Package & Module Layout

- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

## Exact Public Signatures & Data Contracts

### `src/bps_split/contracts.py`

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

## User Stories

### Story 1: Tiered Basis-Point Fee Calculation
As a treasury settlement engineer, I want to deduct a basis-point fee from a gross cent amount based on a `FeeTier`, so that platform fees are computed deterministically using exact integer division.

### Story 2: Exact Pro-Rata Payout Splitting
As a payout orchestrator, I want to distribute the net cent amount across weighted recipients with deterministic +1 cent remainder allocation to leading indices, so that every cent of the gross amount is conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### Story 3: Strict Input Validation
As an API consumer, I want invalid inputs such as negative gross amounts, empty weights, or non-positive weights to be rejected with descriptive `ValueError` exceptions, so that malformed payouts never silently corrupt ledger balances.

## EARS Requirements

- **REQ-1 (Fee Tier Definition)**: THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
- **REQ-2 (Allocation Record)**: THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with integer fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-3 (Gross Amount Validation)**: WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4 (Weights Non-Empty Validation)**: WHEN `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5 (Positive Weight Validation)**: WHEN `allocate_payout` is called with any element `w` in `weights` where `w <= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-6 (Exact Fee & Net Computation)**: WHEN `allocate_payout` receives valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-7 (Pro-Rata & Remainder Distribution)**: WHEN `allocate_payout` distributes `net_cents` across `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) // sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to indices `0 .. rem - 1`.
- **REQ-8 (Cent Conservation Invariant)**: WHEN `allocate_payout` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`.

## Acceptance Scenarios

#### Scenario: Standard fee deduction and even split
- GIVEN `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- WHEN `allocate_payout(10_000, FeeTier.RETAIL, (1, 1))` is called
- THEN `fee_cents` is `35`, `net_cents` is `9_965`, and `shares_cents` is `(4_983, 4_982)`
- AND `fee_cents + sum(shares_cents) == 10_000`

#### Scenario: Zero-fee internal tier with uneven weighted remainder
- GIVEN `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- WHEN `allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))` is called
- THEN `fee_cents` is `0`, `net_cents` is `100`, and `shares_cents` is `(34, 33, 33)`
- AND `fee_cents + sum(shares_cents) == 100`

#### Scenario: Zero gross amount
- GIVEN `gross_cents = 0`, `tier = FeeTier.PRIME`, and `weights = (2, 3)`
- WHEN `allocate_payout(0, FeeTier.PRIME, (2, 3))` is called
- THEN `fee_cents` is `0`, `net_cents` is `0`, and `shares_cents` is `(0, 0)`

#### Scenario: Negative gross amount rejected
- GIVEN `gross_cents = -1`, `tier = FeeTier.PLUS`, and `weights = (1,)`
- WHEN `allocate_payout(-1, FeeTier.PLUS, (1,))` is called
- THEN a `ValueError` is raised

#### Scenario: Empty weights rejected
- GIVEN `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = ()`
- WHEN `allocate_payout(1_000, FeeTier.SOVEREIGN, ())` is called
- THEN a `ValueError` is raised

#### Scenario: Zero or negative weight rejected
- GIVEN `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (2, 0, 1)` or `(2, -1)`
- WHEN `allocate_payout` is called
- THEN a `ValueError` is raised
