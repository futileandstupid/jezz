# Specification: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Overview

The `bps_split` package provides deterministic, exact integer-arithmetic basis-point (bps) fee calculation and pro-rata cent allocation for payout disbursements. All monetary calculations strictly avoid floating-point arithmetic so that total cents are conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### Package Layout
- `src/bps_split/__init__.py`
- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

---

## 2. Public Contracts & Signatures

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

---

## 3. Persona User Stories

- **US-1 (Treasury Operations Engineer):** As a treasury operations engineer, I want to compute platform fees in basis points using exact integer floor division (`(gross_cents * tier_bps) // 10_000`), so that fee deductions never introduce floating-point rounding drift.
- **US-2 (Settlement Systems Developer):** As a settlement systems developer, I want `net_cents` split pro-rata across positive integer weights with remainder cents distributed deterministically to the earliest indices (`0 .. rem - 1`), so that `fee_cents + sum(shares_cents) == gross_cents` holds for every disbursement.
- **US-3 (Risk & Compliance Reviewer):** As a risk and compliance reviewer, I want invalid inputs such as negative gross amounts, empty weight tuples, or non-positive weights to fail fast with a descriptive `ValueError`, so that malformed payout requests cannot be silently processed.

---

## 4. EARS Requirements

- **REQ-01 (Fee Tier Mapping):** WHEN a `FeeTier` value is resolved for fee calculation, THE SYSTEM SHALL map `FeeTier.RETAIL` (`'retail'`) to `35` bps, `FeeTier.PLUS` (`'plus'`) to `20` bps, `FeeTier.PRIME` (`'prime'`) to `10` bps, `FeeTier.SOVEREIGN` (`'sovereign'`) to `3` bps, and `FeeTier.INTERNAL` (`'internal'`) to `0` bps.
- **REQ-02 (Input Validation — Gross Cents):** WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a `ValueError` with a descriptive message.
- **REQ-03 (Input Validation — Weights):** WHEN `allocate_payout` is called with an empty `weights` tuple or any element `weight <= 0`, THE SYSTEM SHALL raise a `ValueError` with a descriptive message.
- **REQ-04 (Exact Fee & Net Computation):** WHEN `allocate_payout` receives valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float`.
- **REQ-05 (Pro-Rata Base & Remainder Distribution):** WHEN `allocate_payout` splits `net_cents` across `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) // sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to indices `0 .. rem - 1`.
- **REQ-06 (Cent Conservation & Return Contract):** WHEN `allocate_payout` completes, THE SYSTEM SHALL return a `SplitAllocation` instance where `len(shares_cents) == len(weights)`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents`.

---

## 5. Acceptance Scenarios

#### Scenario: Exact fee and equal-weight pro-rata split with remainder distribution
GIVEN `gross_cents = 10000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` is `(10000 * 35) // 10_000 == 35`
AND `net_cents` is `10000 - 35 == 9965`
AND `base_i` for each of the 3 weights is `9965 // 3 == 3321` with `rem = 9965 - 9963 == 2`
AND `shares_cents` is `(3322, 3322, 3321)`
AND `fee_cents + sum(shares_cents) == 10000`.

#### Scenario: Zero fee tier (`INTERNAL`) and weighted split
GIVEN `gross_cents = 1000`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (2, 3)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` is `0`
AND `net_cents` is `1000`
AND `shares_cents` is `(400, 600)`
AND `fee_cents + sum(shares_cents) == 1000`.

#### Scenario: Zero gross cents boundary
GIVEN `gross_cents = 0`, `tier = FeeTier.PRIME` (10 bps), and `weights = (1, 2)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN `fee_cents` is `0`
AND `net_cents` is `0`
AND `shares_cents` is `(0, 0)`.

#### Scenario: Reject negative `gross_cents`
GIVEN `gross_cents = -1`, `tier = FeeTier.PLUS`, and `weights = (1,)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN the call raises `ValueError`.

#### Scenario: Reject empty `weights`
GIVEN `gross_cents = 500`, `tier = FeeTier.SOVEREIGN`, and `weights = ()`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN the call raises `ValueError`.

#### Scenario: Reject zero or negative weight
GIVEN `gross_cents = 500`, `tier = FeeTier.RETAIL`, and `weights = (2, 0)` or `(2, -1)`
WHEN `allocate_payout(gross_cents, tier, weights)` is called
THEN the call raises `ValueError`.
