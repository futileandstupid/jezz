# Specification: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package provides deterministic, exact-integer financial fee deduction (in basis points) and weighted pro-rata cent allocation for payouts. All monetary calculations strictly avoid floating-point arithmetic so that total cents are conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### Target Files & Package Layout

- `src/bps_split/contracts.py` — Domain data contracts (`FeeTier`, `SplitAllocation`).
- `src/bps_split/allocator.py` — Payout allocation logic (`allocate_payout`) and fee basis-point lookup table.
- `tests/test_bps_split.py` — Comprehensive `pytest` unit test suite.

---

## 2. Persona User Stories

### US-1: Tiered Basis-Point Fee Deduction
As a **settlement engineer**, I want to deduct platform fees from a gross payout amount in integer cents according to a named `FeeTier` basis-point schedule, so that fee calculations are exact, auditable, and free of floating-point rounding drift.

### US-2: Exact Pro-Rata Remainder Distribution
As a **payout operations specialist**, I want the net payout amount to be split across multiple weighted recipients using exact integer division with any indivisible remainder cents distributed deterministically as `+1` cent to the earliest indices (`0 .. rem - 1`), so that every single cent is strictly conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Input Validation & Strict Data Contracts
As a **platform integrator**, I want invalid payout parameters (negative gross amount, empty weights, non-positive weights, or unexpected fields in serialized models) to be rejected immediately with clear validation errors, so that malformed financial instructions never produce corrupted ledger entries.

---

## 3. Public API & Type Signatures

Target Python version: **Python 3.14**.

### Module `src/bps_split/contracts.py`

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

### Module `src/bps_split/allocator.py`

```python
from bps_split.contracts import FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation: ...
```

### Basis-Point Schedule (Lookup Table)

| `FeeTier` Member | String Value | Basis Points (`tier_bps`) |
| --- | --- | --- |
| `FeeTier.RETAIL` | `"retail"` | `35` |
| `FeeTier.PLUS` | `"plus"` | `20` |
| `FeeTier.PRIME` | `"prime"` | `10` |
| `FeeTier.SOVEREIGN` | `"sovereign"` | `3` |
| `FeeTier.INTERNAL` | `"internal"` | `0` |

---

## 4. Functional & Non-Functional Requirements (EARS)

### Data Contracts & Type Safety
- **REQ-001**: THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- **REQ-002**: THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- **REQ-003**: WHEN unexpected or malformed fields are supplied while constructing or deserializing `SplitAllocation`, THE SYSTEM SHALL reject the input via Pydantic validation (`extra="forbid"`).

### Input Validation
- **REQ-004**: WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-005**: WHEN `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-006**: WHEN `allocate_payout` is called with any element `w <= 0` in `weights`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-007**: WHEN `allocate_payout` is called with an unrecognized `tier` not present in the fee schedule lookup table, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Exact Integer Arithmetic & Conservation
- **REQ-008**: THE SYSTEM SHALL resolve `tier_bps` using a constant dictionary lookup table (`Mapping[FeeTier, int]`) rather than an `if/elif` chain.
- **REQ-009**: WHEN `allocate_payout` computes fees, THE SYSTEM SHALL use exact integer arithmetic only (no `float`): `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents`.
- **REQ-010**: WHEN `allocate_payout` computes recipient shares, THE SYSTEM SHALL compute `total_weight = sum(weights)`, `base_i = (net_cents * weights[i]) // total_weight` for each index `i`, and `rem = net_cents - sum(base)`.
- **REQ-011**: WHEN `rem > 0`, THE SYSTEM SHALL distribute `rem` as `+1` cent to indices `0` through `rem - 1` inclusive (`shares_cents[i] = base_i + 1` for `i < rem`, else `base_i`).
- **REQ-012**: THE SYSTEM SHALL guarantee the conservation invariants `fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)` for every valid invocation.

### Verification
- **REQ-013**: THE SYSTEM SHALL include `pytest` unit tests in `tests/test_bps_split.py` covering all five fee tiers, exact splits, remainder distribution, zero gross payout, single-recipient splits, invalid input error paths, and strict model validation.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee deduction with exact even split
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1)`
- **WHEN** `allocate_payout(100_000, FeeTier.RETAIL, (1, 1))` is called
- **THEN** `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (49_825, 49_825)`, and `fee_cents + sum(shares_cents) == 100_000`.

#### Scenario: Remainder distribution to earliest indices
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(10_000, FeeTier.INTERNAL, (1, 1, 1))` is called
- **THEN** `fee_cents == 0`, `net_cents == 10_000`, `base = (3_333, 3_333, 3_333)`, `rem == 1`, `shares_cents == (3_334, 3_333, 3_333)`, and `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Multi-cent remainder across weighted recipients
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier.PRIME` (10 bps), and `weights = (1, 2, 3)`
- **WHEN** `allocate_payout(10_000, FeeTier.PRIME, (1, 2, 3))` is called
- **THEN** `fee_cents == 10`, `net_cents == 9_990`, `total_weight == 6`, `shares_cents == (1_665, 3_330, 4_995)`, and `fee_cents + sum(shares_cents) == 10_000`.

#### Scenario: Non-zero remainder with heterogeneous weights
- **GIVEN** `gross_cents = 10_003`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (1, 1, 2)`
- **WHEN** `allocate_payout(10_003, FeeTier.SOVEREIGN, (1, 1, 2))` is called
- **THEN** `fee_cents == (10_003 * 3) // 10_000 == 3`, `net_cents == 10_000`, `shares_cents == (2_500, 2_500, 5_000)`, and `fee_cents + sum(shares_cents) == 10_003`.

#### Scenario: Plus tier fee deduction and floor truncation
- **GIVEN** `gross_cents = 1_234`, `tier = FeeTier.PLUS` (20 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(1_234, FeeTier.PLUS, (1, 1, 1))` is called
- **THEN** `fee_cents == (1_234 * 20) // 10_000 == 2`, `net_cents == 1_232`, `base = (410, 410, 410)`, `rem == 2`, `shares_cents == (411, 411, 410)`, and `fee_cents + sum(shares_cents) == 1_234`.

#### Scenario: Zero gross payout
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.RETAIL`, and `weights = (2, 3)`
- **WHEN** `allocate_payout(0, FeeTier.RETAIL, (2, 3))` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`.

#### Scenario: Reject negative gross amount
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.INTERNAL`, and `weights = (1,)`
- **WHEN** `allocate_payout(-1, FeeTier.INTERNAL, (1,))` is called
- **THEN** the system raises `ValueError`.

#### Scenario: Reject empty weights
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = ()`
- **WHEN** `allocate_payout(1_000, FeeTier.RETAIL, ())` is called
- **THEN** the system raises `ValueError`.

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PLUS`, and `weights = (2, 0, 3)` or `(2, -1)`
- **WHEN** `allocate_payout` is called
- **THEN** the system raises `ValueError`.

#### Scenario: Reject unexpected fields on SplitAllocation
- **GIVEN** a payload `{"fee_cents": 0, "net_cents": 100, "shares_cents": (100,), "extra_field": 1}`
- **WHEN** `SplitAllocation.model_validate(payload)` is called
- **THEN** Pydantic raises `ValidationError`.
