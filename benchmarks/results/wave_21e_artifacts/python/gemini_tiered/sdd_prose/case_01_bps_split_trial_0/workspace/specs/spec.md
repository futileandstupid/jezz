# Specification: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package provides deterministic, exact integer arithmetic for computing tier-based basis-point (bps) payout fees and splitting the resulting net payout across weighted recipients without floating-point rounding drift. Every cent of `gross_cents` is strictly conserved across `fee_cents` and `shares_cents`.

### Package & File Layout

- `src/bps_split/__init__.py` — Package exports.
- `src/bps_split/contracts.py` — Domain enumerations and Pydantic data models (`FeeTier`, `SplitAllocation`).
- `src/bps_split/allocator.py` — Fee tier bps lookup table and exact allocation engine (`allocate_payout`).
- `tests/test_bps_split.py` — `pytest` unit test suite covering normal flows, all fee tiers, remainder distribution, and invalid input handling.

---

## 2. Public API & Data Contracts

Target runtime: Python 3.14 with explicit type annotations.

### `src/bps_split/contracts.py`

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
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

### `src/bps_split/allocator.py`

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

### Fee Tier Basis Points Schedule

| `FeeTier` Member | String Value | Basis Points (`tier_bps`) |
| --- | --- | --- |
| `FeeTier.RETAIL` | `"retail"` | `35` |
| `FeeTier.PLUS` | `"plus"` | `20` |
| `FeeTier.PRIME` | `"prime"` | `10` |
| `FeeTier.SOVEREIGN` | `"sovereign"` | `3` |
| `FeeTier.INTERNAL` | `"internal"` | `0` |

---

## 3. User Stories

### US-1: Tier-Based Basis-Point Fee Calculation
As a payout operations engineer, I want to compute platform fees using standardized `FeeTier` basis-point rates with exact integer arithmetic, so that fee deductions are deterministic and never suffer from floating-point precision errors.

### US-2: Weighted Pro-Rata Net Payout Splitting
As a marketplace settlement service, I want to distribute the net payout across multiple recipients according to positive integer weights with deterministic remainder allocation, so that every cent of the gross payout is strictly accounted for.

### US-3: Input Validation & Contract Integrity
As a financial systems maintainer, I want invalid payout amounts, empty weight tuples, non-positive weights, and malformed allocation payloads to be rejected immediately with descriptive errors, so that corrupted accounting states cannot propagate downstream.

---

## 4. Functional Requirements (EARS)

- **REQ-01 (FeeTier Enumeration)**: THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
- **REQ-02 (SplitAllocation Model)**: THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`, rejecting unexpected extra fields.
- **REQ-03 (Lookup Table Control Flow)**: THE SYSTEM SHALL resolve `tier_bps` from `FeeTier` via a constant lookup table (`dict[FeeTier, int]`) rather than an `if/elif` chain.
- **REQ-04 (Negative Gross Rejection)**: WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-05 (Empty Weights Rejection)**: WHEN `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-06 (Non-Positive Weight Rejection)**: WHEN `allocate_payout` is called with any element `w <= 0` in `weights`, THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-07 (Unsupported Tier Rejection)**: WHEN `allocate_payout` is called with a `tier` not present in the `FeeTier` bps lookup table, THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-08 (Exact Fee and Net Computation)**: WHEN valid inputs are provided to `allocate_payout`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-09 (Pro-Rata Base Shares)**: WHEN computing recipient shares, THE SYSTEM SHALL compute `total_weight = sum(weights)` and `base_i = (net_cents * weights[i]) // total_weight` for each index `i` in `0 .. len(weights) - 1` using exact integer arithmetic.
- **REQ-10 (Deterministic Remainder Distribution)**: WHEN `rem = net_cents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each share at indices `0 .. rem - 1` and `+0` cents to indices `rem .. len(weights) - 1`.
- **REQ-11 (Strict Cent Conservation)**: FOR ALL valid calls to `allocate_payout`, THE SYSTEM SHALL guarantee `fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)`.
- **REQ-12 (Zero Gross Handling)**: WHEN `gross_cents == 0` and `weights` is non-empty with all positive integer weights, THE SYSTEM SHALL return `SplitAllocation(fee_cents=0, net_cents=0, shares_cents=(0, ..., 0))` with length matching `weights`.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier payout with remainder distributed to leading indices
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == (33_217, 33_217, 33_216)`, and `fee_cents + sum(shares_cents) == 100_000`

#### Scenario: Sovereign tier payout with unequal weights and single-cent remainder
- **GIVEN** `gross_cents = 10_001`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (2, 3, 5)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 3`, `net_cents == 9_998`, `shares_cents == (2_000, 2_999, 4_999)`, and `fee_cents + sum(shares_cents) == 10_001`

#### Scenario: Internal tier applies zero basis points
- **GIVEN** `gross_cents = 500`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 2)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 500`, `shares_cents == (167, 333)`, and `fee_cents + sum(shares_cents) == 500`

#### Scenario: All fee tiers apply exact basis-point rates
- **GIVEN** `gross_cents = 10_000` and `weights = (1,)`
- **WHEN** `allocate_payout` is called for each `FeeTier` (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`)
- **THEN** `fee_cents` equals `35`, `20`, `10`, `3`, and `0` respectively, and `net_cents` equals `9_965`, `9_980`, `9_990`, `9_997`, and `10_000` respectively

#### Scenario: Zero gross payout allocates zero fee and zero shares
- **GIVEN** `gross_cents = 0`, `tier = FeeTier.PLUS`, and `weights = (1, 4)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`

#### Scenario: Negative gross payout is rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier.RETAIL`, and `weights = (1,)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Empty weights tuple is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PRIME`, and `weights = ()`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Zero or negative weight is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier.PRIME`, and `weights = (1, 0)` or `weights = (2, -3)`
- **WHEN** `allocate_payout(gross_cents, tier, weights)` is called
- **THEN** a `ValueError` is raised

#### Scenario: SplitAllocation rejects unexpected extra fields
- **GIVEN** keyword arguments `fee_cents=0, net_cents=100, shares_cents=(100,), extra_field=1`
- **WHEN** `SplitAllocation(...)` is instantiated
- **THEN** a Pydantic `ValidationError` is raised

---

## 6. Non-Functional & Governance Constraints

- **No Floating-Point Arithmetic**: All calculations in `allocator.py` must use Python `int` arithmetic (`*`, `//`, `-`, `+`, `sum`).
- **Strict Typing**: Full PEP 484 / Python 3.14 type annotations across all modules.
- **Verification**: `tests/test_bps_split.py` must verify all acceptance scenarios, conservation invariants across varied gross amounts and weight distributions, and error paths using `pytest`.
