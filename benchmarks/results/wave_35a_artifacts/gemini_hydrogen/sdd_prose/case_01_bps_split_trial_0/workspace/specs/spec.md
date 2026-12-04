# Specification: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package provides deterministic, exact-integer financial payout fee deduction and pro-rata share allocation in cents across weighted recipients based on a basis-points (`bps`) fee tier.

Target runtime: Python 3.14, using `enum.StrEnum`, `pydantic.BaseModel`, and `pytest`.

---

## 2. Package & Public API Signatures

### 2.1 File Layout
- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

### 2.2 `src/bps_split/contracts.py`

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

### 2.3 `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

---

## 3. User Stories

### US-1: Fee Tier & Allocation Contract
**As a** treasury systems developer,  
**I want** strongly typed `FeeTier` (`StrEnum`) and `SplitAllocation` (`BaseModel`) contracts,  
**so that** fee tiers and payout breakdown records are validated, self-documenting, and serializable across service boundaries.

### US-2: Exact Integer Fee & Net Calculation
**As a** settlement engineer,  
**I want** `allocate_payout` to compute platform fees in basis points using exact integer floor division,  
**so that** no floating-point rounding drift ever occurs in financial ledgers.

### US-3: Remainder-Conserving Pro-Rata Split
**As a** payout operations lead,  
**I want** `allocate_payout` to distribute net cents across positive integer weights with deterministic `+1` cent remainder allocation to the earliest indices,  
**so that** every cent of `gross_cents` is strictly conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### US-4: Input Validation & Fault Safety
**As a** platform reliability engineer,  
**I want** `allocate_payout` to reject negative gross amounts, empty weight tuples, and non-positive weights with descriptive `ValueError` exceptions,  
**so that** invalid payout requests fail fast without corrupting downstream balances.

---

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `allocate_payout` resolves a `FeeTier`, THE SYSTEM SHALL map `FeeTier.RETAIL` to `35` bps, `FeeTier.PLUS` to `20` bps, `FeeTier.PRIME` to `10` bps, `FeeTier.SOVEREIGN` to `3` bps, and `FeeTier.INTERNAL` to `0` bps via a lookup table.
- **REQ-2 (Gross Cents Validation):** WHEN `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-3 (Weights Non-Empty Validation):** WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4 (Positive Weight Validation):** WHEN any element in `weights` is `<= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5 (Exact Integer Fee & Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float` operations.
- **REQ-6 (Pro-Rata Base Share Calculation):** WHEN `net_cents` is split across `weights`, THE SYSTEM SHALL compute each base share as `base_i = (net_cents * weights[i]) // sum(weights)` using exact integer arithmetic.
- **REQ-7 (Deterministic Remainder Distribution):** WHEN `rem = net_cents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each index `i` in `0 .. rem - 1`, ensuring `sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`.
- **REQ-8 (Structured Output):** WHEN `allocate_payout` completes, THE SYSTEM SHALL return a `SplitAllocation` instance containing `fee_cents`, `net_cents`, and `shares_cents` as `tuple[int, ...]`.

---

## 5. Acceptance Scenarios

#### Scenario: Standard retail payout with exact split and remainder distribution
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents` equals `(10_000 * 35) // 10_000 = 35`, `net_cents` equals `9_965`, base shares are `(3321, 3321, 3321)` with `rem = 2`, and `shares_cents` equals `(3322, 3322, 3321)` such that `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Zero gross payout
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PRIME`, and `weights = (2, 3)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** it returns `SplitAllocation(fee_cents=0, net_cents=0, shares_cents=(0, 0))`.

#### Scenario: Internal tier with zero fee
- **GIVEN** `gross_cents = 1_005`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 2, 3)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents` equals `0`, `net_cents` equals `1_005`, and `sum(shares_cents) == 1_005`.

#### Scenario: All fee tiers map to expected basis points
- **GIVEN** `gross_cents = 10_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for each of `RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, and `INTERNAL`
- **THEN** `fee_cents` equals `35`, `20`, `10`, `3`, and `0` respectively, and `shares_cents[0] == net_cents`.

#### Scenario: Reject negative gross cents
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.RETAIL`, and `weights = (1,)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject empty weights
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.PLUS`, and `weights = ()`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.SOVEREIGN`, and `weights = (2, 0, 1)` or `(2, -1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised.
