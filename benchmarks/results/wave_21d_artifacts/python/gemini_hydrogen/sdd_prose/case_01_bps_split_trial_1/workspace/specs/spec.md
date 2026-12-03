# Specification: bps_split

## 1. Overview

The `bps_split` package provides deterministic, exact-integer basis-point (bps) fee deduction and pro-rata payout splitting for monetary amounts denominated in integer cents. It targets Python 3.14 and enforces strict cent conservation without floating-point arithmetic.

## 2. Package & Public Signatures

### 2.1 File Layout
- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

### 2.2 Public Types & Functions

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
) -> SplitAllocation: ...
```

## 3. Persona User Stories

- **US-1 (Treasury / Settlement Engineer):** As a settlement engineer, I want to deduct a tier-based basis-point fee from a gross cent amount using exact integer floor division, so that fee calculations never suffer from floating-point rounding drift.
- **US-2 (Platform Payout Operator):** As a payout operator, I want to split the net cent payout across weighted recipients with deterministic +1 cent remainder distribution to leading recipients, so that `fee_cents + sum(shares_cents)` always equals `gross_cents`.
- **US-3 (API / Integration Consumer):** As an integration consumer, I want invalid inputs (negative gross amounts, empty weights, or non-positive weights) to fail immediately with a descriptive `ValueError`, so that malformed settlement requests are never silently processed.

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN mapping a `FeeTier` value to basis points, THE SYSTEM SHALL resolve `RETAIL` (`"retail"`) to `35`, `PLUS` (`"plus"`) to `20`, `PRIME` (`"prime"`) to `10`, `SOVEREIGN` (`"sovereign"`) to `3`, and `INTERNAL` (`"internal"`) to `0` using a lookup table.
- **REQ-2 (Gross Cent Validation):** WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a `ValueError` with a descriptive message.
- **REQ-3 (Weights Non-Empty Validation):** WHEN `allocate_payout` is called with an empty `weights` tuple, THE SYSTEM SHALL raise a `ValueError` with a descriptive message.
- **REQ-4 (Positive Weight Validation):** WHEN `allocate_payout` is called with any element in `weights` having value `<= 0`, THE SYSTEM SHALL raise a `ValueError` with a descriptive message.
- **REQ-5 (Exact Integer Fee & Net Calculation):** WHEN `allocate_payout` receives valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-6 (Pro-Rata Base & Remainder Distribution):** WHEN `allocate_payout` splits `net_cents` across `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) // sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to indices `0` through `rem - 1` inclusive.
- **REQ-7 (Strict Cent Conservation):** WHEN `allocate_payout` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee `sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`.
- **REQ-8 (Structured Contract Modeling):** WHEN constructing `SplitAllocation`, THE SYSTEM SHALL validate `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` as a `pydantic.BaseModel`.

## 5. Acceptance Scenarios

#### Scenario: Standard fee deduction and even split
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(10_000, FeeTier.RETAIL, (1, 1))` is called
- **THEN** `fee_cents == 35`, `net_cents == 9_965`, `shares_cents == (4_983, 4_982)`, and `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Remainder distribution across unequal weights
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(100, FeeTier.INTERNAL, (1, 1, 1))` is called
- **THEN** `fee_cents == 0`, `net_cents == 100`, `shares_cents == (34, 33, 33)`, and `fee_cents + sum(shares_cents) == 100`.

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PRIME` (10 bps), and `weights = (2, 3)`
- **WHEN** `allocate_payout(0, FeeTier.PRIME, (2, 3))` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`.

#### Scenario: All fee tiers resolve to exact basis points
- **GIVEN** `gross_cents = 10_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for each of `RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, and `INTERNAL`
- **THEN** `fee_cents` equals `35`, `20`, `10`, `3`, and `0` respectively, and `shares_cents` equals `(10_000 - fee_cents,)`.

#### Scenario: Reject negative gross cents
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.INTERNAL`, and `weights = (1,)`
- **WHEN** `allocate_payout(-1, FeeTier.INTERNAL, (1,))` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject empty weights
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.PLUS`, and `weights = ()`
- **WHEN** `allocate_payout(100, FeeTier.PLUS, ())` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.SOVEREIGN`, and `weights = (2, 0)` or `(2, -1)`
- **WHEN** `allocate_payout` is called
- **THEN** a `ValueError` is raised.
