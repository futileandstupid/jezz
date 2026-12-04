# Specification: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package provides deterministic, exact-integer financial payout fee computation and weighted pro-rata cent allocation in Python 3.14. Given a gross payout in integer cents, a `FeeTier`, and a non-empty tuple of strictly positive integer weights, the system deducts a basis-point (bps) fee using floor integer division and distributes the remaining net cents across recipients while strictly conserving total cents (`fee_cents + sum(shares_cents) == gross_cents`) without floating-point arithmetic.

## 2. Package Layout & Public Contracts

### Modules
- `src/bps_split/__init__.py`
- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

### Exact Public Signatures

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

### Basis-Point Schedule (Lookup Table)

| `FeeTier` Member | String Value | Fee Rate (bps) |
| :--- | :--- | ---: |
| `FeeTier.RETAIL` | `"retail"` | `35` |
| `FeeTier.PLUS` | `"plus"` | `20` |
| `FeeTier.PRIME` | `"prime"` | `10` |
| `FeeTier.SOVEREIGN` | `"sovereign"` | `3` |
| `FeeTier.INTERNAL` | `"internal"` | `0` |

## 3. User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a **payments engineer**, I want to compute platform fees in integer cents from a gross payout amount and a typed `FeeTier`, so that fee deductions are exact, auditable, and free from floating-point rounding drift.

### US-2: Weighted Pro-Rata Payout Splitting with Exact Conservation
As a **treasury operations lead**, I want net payout cents split across multiple recipients by integer weights with any integer-division remainder distributed deterministically (`+1` cent to indices `0 .. rem - 1`), so that `fee_cents + sum(shares_cents) == gross_cents` always holds without losing or creating cents.

### US-3: Strict Input Validation
As a **settlement service integrator**, I want invalid payout parameters (negative gross amounts, empty weight tuples, or non-positive weights) rejected immediately with descriptive `ValueError` exceptions, so that corrupted accounting records are never produced.

### US-4: Typed Data Contracts
As a **downstream API consumer**, I want fee tiers modeled as `enum.StrEnum` and allocation results modeled as `pydantic.BaseModel`, so that inputs and outputs validate cleanly and serialize predictably.

## 4. EARS Requirements

- **REQ-1 (Fee Tier Enum)**: THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- **REQ-2 (Allocation Record Model)**: THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with exact fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-3 (Fee Schedule Lookup)**: WHEN `allocate_payout` resolves the basis points for `tier`, THE SYSTEM SHALL look up `tier_bps` from a mapping table (`RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, `INTERNAL -> 0`) rather than a long `if/elif` chain.
- **REQ-4 (Negative Gross Rejection)**: WHEN `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5 (Empty Weights Rejection)**: WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-6 (Non-Positive Weight Rejection)**: WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-7 (Exact Integer Fee Computation)**: WHEN valid inputs are provided to `allocate_payout`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-8 (Weighted Base Share Computation)**: WHEN `net_cents` is allocated across `weights`, THE SYSTEM SHALL compute `total_weight = sum(weights)` and `base_i = (net_cents * weights[i]) // total_weight` for each index `i` in `0 .. len(weights) - 1` using exact integer arithmetic.
- **REQ-9 (Deterministic Remainder Distribution)**: WHEN `rem = net_cents - sum(base)` is greater than zero, THE SYSTEM SHALL add `+1` cent to each index `i` in `0 .. rem - 1` (leaving indices `rem .. len(weights) - 1` at `base_i`) to produce `shares_cents` as a `tuple[int, ...]`.
- **REQ-10 (Strict Cent Conservation)**: WHEN `allocate_payout` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee `fee_cents + net_cents == gross_cents`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents`.
- **REQ-11 (Zero Gross Handling)**: WHEN `gross_cents == 0` and `weights` is non-empty with all weights `> 0`, THE SYSTEM SHALL return `SplitAllocation(fee_cents=0, net_cents=0, shares_cents=(0, ..., 0))` with length matching `len(weights)`.
- **REQ-12 (Verification Suite)**: THE SYSTEM SHALL provide `pytest` unit tests in `tests/test_bps_split.py` covering all fee tiers, exact remainder distribution, zero gross, large integer amounts, cent conservation invariants, and all validation error paths.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and equal split with remainder
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 35`, `net_cents == 9_965`, `base == (3321, 3321, 3321)`, `rem == 2`, and `shares_cents == (3322, 3322, 3321)`
- **AND** `fee_cents + sum(shares_cents) == 10_000`

#### Scenario: Internal tier zero fee with weighted uneven split
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 2, 3)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 100`, `base == (16, 33, 50)`, `rem == 1`, and `shares_cents == (17, 33, 50)`
- **AND** `fee_cents + sum(shares_cents) == 100`

#### Scenario: Plus, Prime, and Sovereign tier basis-point accuracy
- **GIVEN** `gross_cents = 100_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for `FeeTier.PLUS`, `FeeTier.PRIME`, and `FeeTier.SOVEREIGN`
- **THEN** `fee_cents` equals `200`, `100`, and `30` respectively
- **AND** `shares_cents` equals `(99_800,)`, `(99_900,)`, and `(99_970,)` respectively

#### Scenario: Small gross amount where floor fee is zero
- **GIVEN** `gross_cents = 10`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 10`, and `shares_cents == (4, 3, 3)`

#### Scenario: Zero gross payout with valid weights
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PRIME`, and `weights = (2, 5)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`

#### Scenario: Reject negative gross_cents
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.RETAIL`, and `weights = (1,)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Reject empty weights tuple
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PLUS`, and `weights = ()`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = (2, 0, 3)` or `(2, -1, 3)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised
