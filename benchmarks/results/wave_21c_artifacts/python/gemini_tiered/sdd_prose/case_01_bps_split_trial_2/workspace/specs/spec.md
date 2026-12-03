# Specification: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Overview

The `bps_split` package provides deterministic, exact-integer basis-point (bps) fee deduction and weighted pro-rata payout allocation in integer cents. It targets Python 3.14, enforces strict Pydantic data contracts, avoids floating-point arithmetic entirely, and guarantees exact cent conservation (`fee_cents + sum(shares_cents) == gross_cents`).

---

## 2. Package Layout & Exact Public Signatures

### Modules
- `src/bps_split/__init__.py` — package marker and optional re-exports.
- `src/bps_split/contracts.py` — domain enums and Pydantic models.
- `src/bps_split/allocator.py` — basis-point lookup table and payout allocation logic.
- `tests/test_bps_split.py` — `pytest` unit test suite covering normal flows, invariants, and edge cases.

### Public Types (`src/bps_split/contracts.py`)

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict

class FeeTier(StrEnum):
    RETAIL = "retail"       # 35 bps
    PLUS = "plus"           # 20 bps
    PRIME = "prime"         # 10 bps
    SOVEREIGN = "sovereign" # 3 bps
    INTERNAL = "internal"   # 0 bps

class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

### Public Functions (`src/bps_split/allocator.py`)

```python
from bps_split.contracts import FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

### Basis-Point Schedule (Lookup Table)

| `FeeTier` Member | String Value | Fee Rate (bps) |
| --- | --- | --- |
| `FeeTier.RETAIL` | `"retail"` | `35` |
| `FeeTier.PLUS` | `"plus"` | `20` |
| `FeeTier.PRIME` | `"prime"` | `10` |
| `FeeTier.SOVEREIGN` | `"sovereign"` | `3` |
| `FeeTier.INTERNAL` | `"internal"` | `0` |

---

## 3. Persona User Stories

### Story 1 — Deterministic Fee Deduction by Tier
As a **settlement engineer**, I want to deduct a basis-point fee from a gross integer cent amount using a strongly typed `FeeTier`, so that platform fees are computed reproducibly without floating-point rounding drift.

### Story 2 — Exact Pro-Rata Weighted Split with Remainder Conservation
As a **treasury operations analyst**, I want the net payout after fees to be distributed across recipients according to positive integer weights with any indivisible remainder cents assigned deterministically to the earliest indices, so that every single cent of `gross_cents` is accounted for (`fee_cents + sum(shares_cents) == gross_cents`).

### Story 3 — Strict Input Validation & Contract Safety
As a **platform developer**, I want invalid inputs (negative gross amounts, empty weight tuples, non-positive weights, or unexpected model fields) to fail fast with descriptive `ValueError` exceptions, so that corrupted payout instructions never propagate downstream.

---

## 4. EARS Functional & Non-Functional Requirements

- **REQ-01 (Fee Tier Mapping):** WHEN `allocate_payout` resolves the basis-point rate for a `FeeTier`, THE SYSTEM SHALL look up `tier_bps` from a constant mapping (`RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, `INTERNAL -> 0`) rather than an `if/elif` chain.
- **REQ-02 (Negative Gross Rejection):** WHEN `gross_cents < 0` is passed to `allocate_payout`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-03 (Empty Weights Rejection):** WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-04 (Non-Positive Weight Rejection):** WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-05 (Exact Integer Fee Calculation):** WHEN `allocate_payout` computes the fee and net payout for valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic with zero floating-point operations.
- **REQ-06 (Pro-Rata Base Shares):** WHEN `allocate_payout` distributes `net_cents` across `weights`, THE SYSTEM SHALL compute `total_weight = sum(weights)` and each recipient's base share `base_i = (net_cents * weights[i]) // total_weight` using exact integer floor division.
- **REQ-07 (Deterministic Remainder Distribution):** WHEN `rem = net_cents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each index `i` in `0 .. rem - 1` (producing `shares_cents[i] = base_i + (1 if i < rem else 0)`), guaranteeing `sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`.
- **REQ-08 (Zero Gross Handling):** WHEN `gross_cents == 0` with valid `tier` and `weights`, THE SYSTEM SHALL return `SplitAllocation(fee_cents=0, net_cents=0, shares_cents=(0, ..., 0))` with `len(shares_cents) == len(weights)`.
- **REQ-09 (Strict Data Contract):** WHEN `SplitAllocation` is instantiated or validated from external data containing unexpected fields, THE SYSTEM SHALL reject the payload via Pydantic `ConfigDict(extra="forbid")`.
- **REQ-10 (Exact Arithmetic Conservation Invariant):** WHEN `allocate_payout` succeeds for any valid input, THE SYSTEM SHALL return a `SplitAllocation` where `fee_cents >= 0`, `net_cents >= 0`, `all(s >= 0 for s in shares_cents)`, `len(shares_cents) == len(weights)`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents`.

---

## 5. Acceptance Scenarios

#### Scenario: Standard Retail Fee and Even Split
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(100_000, FeeTier.RETAIL, (1, 1))` is called
- **THEN** `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (49_825, 49_825)`, and `fee_cents + sum(shares_cents) == 100_000`

#### Scenario: Weighted Split with Remainder Distributed to Lowest Indices
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(10_000, FeeTier.INTERNAL, (1, 1, 1))` is called
- **THEN** `fee_cents == 0`, `net_cents == 10_000`, base shares are `(3333, 3333, 3333)` with `rem = 1`, `shares_cents == (3334, 3333, 3333)`, and `fee_cents + sum(shares_cents) == 10_000`

#### Scenario: Multiple Remainder Cents Assigned to Indices `0 .. rem - 1`
- **GIVEN** `gross_cents = 10`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1, 1)`
- **WHEN** `allocate_payout(10, FeeTier.INTERNAL, (1, 1, 1, 1))` is called
- **THEN** `fee_cents == 0`, `net_cents == 10`, base shares are `(2, 2, 2, 2)` with `rem = 2`, and `shares_cents == (3, 3, 2, 2)`

#### Scenario: All Five Fee Tiers Apply Exact Basis-Point Rates
- **GIVEN** `gross_cents = 10_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for each `FeeTier` (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`)
- **THEN** `fee_cents` is `35`, `20`, `10`, `3`, and `0` respectively, and `net_cents` is `9_965`, `9_980`, `9_990`, `9_997`, and `10_000` respectively

#### Scenario: Fee Truncation Uses Floor Integer Division
- **GIVEN** `gross_cents = 999`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (2, 3)`
- **WHEN** `allocate_payout(999, FeeTier.SOVEREIGN, (2, 3))` is called
- **THEN** `fee_cents == (999 * 3) // 10_000 == 0`, `net_cents == 999`, base shares are `(399, 599)` with `rem = 1`, `shares_cents == (400, 599)`, and `fee_cents + sum(shares_cents) == 999`

#### Scenario: Zero Gross Amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PLUS`, and `weights = (5, 10, 15)`
- **WHEN** `allocate_payout(0, FeeTier.PLUS, (5, 10, 15))` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0, 0)`

#### Scenario: Reject Negative Gross Amount
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.RETAIL`, and `weights = (1,)`
- **WHEN** `allocate_payout(-1, FeeTier.RETAIL, (1,))` is called
- **THEN** a `ValueError` is raised

#### Scenario: Reject Empty Weights
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.PRIME`, and `weights = ()`
- **WHEN** `allocate_payout(100, FeeTier.PRIME, ())` is called
- **THEN** a `ValueError` is raised

#### Scenario: Reject Zero or Negative Weight
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.PRIME`, and `weights = (2, 0, 3)` or `weights = (2, -1)`
- **WHEN** `allocate_payout` is called
- **THEN** a `ValueError` is raised

#### Scenario: Reject Unexpected Fields on SplitAllocation
- **GIVEN** an input dict `{"fee_cents": 0, "net_cents": 10, "shares_cents": (10,), "unexpected": 1}`
- **WHEN** `SplitAllocation.model_validate(...)` is called
- **THEN** a Pydantic `ValidationError` is raised
