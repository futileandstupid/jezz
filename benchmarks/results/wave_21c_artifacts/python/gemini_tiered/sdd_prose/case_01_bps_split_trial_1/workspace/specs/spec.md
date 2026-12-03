# Specification: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Overview

The `bps_split` package provides deterministic, exact integer arithmetic for deducting basis-point (bps) platform fees by tier and distributing the remaining net payout across weighted recipients without floating-point rounding drift. Every cent of `gross_cents` is strictly conserved across `fee_cents` and `shares_cents`.

## 2. Package Structure & Public API Signatures

Target runtime: **Python 3.14**.

### 2.1 Module Layout

- `src/bps_split/contracts.py` — Domain enum and Pydantic data contract.
- `src/bps_split/allocator.py` — Fee tier basis-point lookup table and payout allocation function.
- `tests/test_bps_split.py` — `pytest` unit test suite covering normal flows, invariants, and error paths.

### 2.2 Public Types & Functions

#### `src/bps_split/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

#### `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation

TIER_BPS: dict[FeeTier, int] = {
    FeeTier.RETAIL: 35,
    FeeTier.PLUS: 20,
    FeeTier.PRIME: 10,
    FeeTier.SOVEREIGN: 3,
    FeeTier.INTERNAL: 0,
}


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

## 3. Persona User Stories

### US-1: Basis-Point Fee Deduction by Tier
As a **settlement engineer**, I want to deduct tier-specific basis-point fees from a gross payout in integer cents using exact integer division, so that platform revenue is calculated consistently without floating-point drift.

### US-2: Deterministic Pro-Rata Share Allocation
As a **treasury operator**, I want net payout cents to be split across weighted recipients with any remainder cents distributed deterministically to the earliest recipients (`0 .. rem - 1`), so that `fee_cents + sum(shares_cents) == gross_cents` always holds.

### US-3: Strict Input Validation & Contract Integrity
As a **risk and compliance reviewer**, I want invalid inputs (negative gross amounts, empty weight tuples, non-positive weights, or unexpected model fields) to fail fast with descriptive errors, so that malformed settlement instructions cannot silently corrupt ledger balances.

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling
- **REQ-1**: THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
- **REQ-2**: THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-3**: WHEN unexpected or malformed fields are supplied to `SplitAllocation`, THE SYSTEM SHALL reject validation (via `extra="forbid"`).

### 4.2 Input Validation
- **REQ-4**: WHEN `gross_cents < 0`, THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-5**: WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-6**: WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-7**: WHEN `tier` is not a valid `FeeTier` present in the tier basis-point lookup table, THE SYSTEM SHALL raise `ValueError` with a descriptive message.

### 4.3 Exact Integer Fee & Pro-Rata Allocation
- **REQ-8**: THE SYSTEM SHALL resolve `tier_bps` from a mapping/lookup table rather than an `if/elif` chain.
- **REQ-9**: THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-10**: THE SYSTEM SHALL compute each recipient's base share as `base_i = (net_cents * weights[i]) // sum(weights)` for `0 <= i < len(weights)` using exact integer arithmetic.
- **REQ-11**: THE SYSTEM SHALL compute `rem = net_cents - sum(base)` and add `+1` cent to indices `0 .. rem - 1` (leaving indices `rem .. len(weights) - 1` at `base_i`) to form `shares_cents: tuple[int, ...]`.
- **REQ-12**: THE SYSTEM SHALL guarantee the conservation invariants `sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents` for all valid inputs.

### 4.4 Verification
- **REQ-13**: THE SYSTEM SHALL include `pytest` unit tests in `tests/test_bps_split.py` covering all five `FeeTier` rates, remainder distribution, zero `gross_cents`, large integer amounts, conservation invariants, and all validation failure paths.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee deduction and even split
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (49_825, 49_825)`, and `fee_cents + sum(shares_cents) == 100_000`

#### Scenario: Remainder cents distributed deterministically to leading indices
- **GIVEN** `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 100`, `base = (33, 33, 33)`, `rem = 1`, and `shares_cents == (34, 33, 33)`

#### Scenario: Multi-cent remainder distributed across indices 0 .. rem - 1
- **GIVEN** `gross_cents = 10`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 10`, `base = (2, 2, 2, 2)`, `rem = 2`, and `shares_cents == (3, 3, 2, 2)`

#### Scenario: Asymmetric weights with non-zero fee tier (PLUS / PRIME / SOVEREIGN)
- **GIVEN** `gross_cents = 50_000`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (2, 3, 5)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 15`, `net_cents == 49_985`, `shares_cents == (9_997, 14_996, 24_992)`, and `fee_cents + sum(shares_cents) == 50_000`

#### Scenario: Zero gross payout
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PRIME` (10 bps), and `weights = (3, 7)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`

#### Scenario: Negative gross payout is rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.RETAIL`, and `weights = (1,)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** the call raises `ValueError`

#### Scenario: Empty weights tuple is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PLUS`, and `weights = ()`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** the call raises `ValueError`

#### Scenario: Zero or negative weight is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PLUS`, and `weights = (5, 0)` or `weights = (5, -2)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** the call raises `ValueError`

#### Scenario: Unexpected field on SplitAllocation is rejected
- **GIVEN** a payload `{"fee_cents": 0, "net_cents": 100, "shares_cents": (100,), "extra_field": 1}`
- **WHEN** `SplitAllocation.model_validate(payload)` is called
- **THEN** Pydantic raises `ValidationError`
