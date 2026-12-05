# Specification: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Overview

The `bps_split` package provides deterministic, exact-integer basis-point (bps) fee deduction and pro-rata payout allocation across weighted recipients. It targets Python 3.14, enforces strict type safety with `enum.StrEnum` and `pydantic.BaseModel`, uses a lookup table for fee-tier basis points, and strictly conserves monetary cents without floating-point arithmetic.

## 2. Package Layout & Public API Signatures

### Package Structure
- `src/bps_split/__init__.py`
- `src/bps_split/contracts.py`
- `src/bps_split/allocator.py`
- `tests/test_bps_split.py`

### Public Types (`src/bps_split/contracts.py`)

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

### Public Functions (`src/bps_split/allocator.py`)

```python
from bps_split.contracts import FeeTier, SplitAllocation

def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation: ...
```

## 3. Persona User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a treasury settlement engineer, I want to deduct a tier-specific basis-point fee from a gross payout in integer cents, so that platform fees are computed deterministically without floating-point drift.

### US-2: Weighted Pro-Rata Net Distribution with Cent Conservation
As a payout operations specialist, I want the post-fee net cents to be split across recipients according to positive integer weights with remainder cents deterministically assigned to the leading indices, so that every single cent of `gross_cents` is accounted for (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Fail-Fast Input Validation
As an API integrator, I want invalid gross amounts, empty weight tuples, non-positive weights, or malformed allocation payloads to be rejected immediately with descriptive errors, so that corrupted settlement instructions never produce silent misallocations.

## 4. EARS Requirements

### REQ-1: Fee Tier Enumeration & Basis-Point Lookup
- THE SYSTEM SHALL define `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"` (35 bps), `PLUS = "plus"` (20 bps), `PRIME = "prime"` (10 bps), `SOVEREIGN = "sovereign"` (3 bps), and `INTERNAL = "internal"` (0 bps).
- WHEN resolving the basis points for a `FeeTier`, THE SYSTEM SHALL use a constant lookup mapping rather than an `if/elif` chain.

### REQ-2: Allocation Result Contract
- THE SYSTEM SHALL define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- WHEN unexpected fields are supplied to `SplitAllocation`, THE SYSTEM SHALL reject the payload (forbidding extra fields).

### REQ-3: Input Validation
- WHEN `allocate_payout` is called with `gross_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- WHEN `allocate_payout` is called with an empty `weights` tuple (`len(weights) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- WHEN `allocate_payout` is called with any element `w <= 0` in `weights`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### REQ-4: Exact Integer Fee & Net Computation
- WHEN `allocate_payout` receives valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic without `float` operations.

### REQ-5: Pro-Rata Split & Remainder Distribution
- WHEN `allocate_payout` distributes `net_cents` across `weights`, THE SYSTEM SHALL compute `total_weight = sum(weights)` and `base_i = (net_cents * weights[i]) // total_weight` for each index `i`.
- WHEN `rem = net_cents - sum(base)` is non-zero, THE SYSTEM SHALL add `+1` cent to each index `i` in `0 .. rem - 1` so that `shares_cents[i] = base_i + (1 if i < rem else 0)`.
- THE SYSTEM SHALL guarantee the invariants `sum(shares_cents) == net_cents`, `fee_cents + sum(shares_cents) == gross_cents`, and `len(shares_cents) == len(weights)` for all valid inputs.

### REQ-6: Verification Suite
- THE SYSTEM SHALL provide unit tests in `tests/test_bps_split.py` executable via `pytest` covering every `FeeTier`, exact truncation, remainder distribution, zero gross amount, single recipient, large integer payouts, strict conservation, and all validation failure paths.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and remainder distribution across equal weights
- GIVEN `gross_cents = 10_000`, `tier = FeeTier.RETAIL` (35 bps), and `weights = (1, 1, 1)`
- WHEN `allocate_payout(10_000, FeeTier.RETAIL, (1, 1, 1))` is called
- THEN `fee_cents == 35`, `net_cents == 9_965`, `shares_cents == (3_322, 3_322, 3_321)`, and `fee_cents + sum(shares_cents) == 10_000`

#### Scenario: All fee tiers apply exact integer basis-point floor division
- GIVEN `gross_cents = 123_456` and `weights = (1,)`
- WHEN `allocate_payout` is called for each `FeeTier` (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`)
- THEN `fee_cents` equals `(123_456 * tier_bps) // 10_000` (432, 246, 123, 37, and 0 respectively), `net_cents == 123_456 - fee_cents`, and `shares_cents == (net_cents,)`

#### Scenario: Unequal weights with remainder distributed to leading indices
- GIVEN `gross_cents = 100`, `tier = FeeTier.INTERNAL` (0 bps), and `weights = (1, 2, 4)`
- WHEN `allocate_payout(100, FeeTier.INTERNAL, (1, 2, 4))` is called
- THEN `fee_cents == 0`, `net_cents == 100`, base shares are `(14, 28, 57)` with `rem = 1`, and `shares_cents == (15, 28, 57)`

#### Scenario: Zero gross payout produces zero fee and zero shares
- GIVEN `gross_cents = 0`, `tier = FeeTier.PLUS`, and `weights = (3, 7)`
- WHEN `allocate_payout(0, FeeTier.PLUS, (3, 7))` is called
- THEN `fee_cents == 0`, `net_cents == 0`, and `shares_cents == (0, 0)`

#### Scenario: Reject negative gross_cents
- GIVEN `gross_cents = -1`, `tier = FeeTier.PRIME`, and `weights = (1,)`
- WHEN `allocate_payout(-1, FeeTier.PRIME, (1,))` is called
- THEN a `ValueError` is raised with a descriptive message

#### Scenario: Reject empty weights
- GIVEN `gross_cents = 1_000`, `tier = FeeTier.SOVEREIGN`, and `weights = ()`
- WHEN `allocate_payout(1_000, FeeTier.SOVEREIGN, ())` is called
- THEN a `ValueError` is raised with a descriptive message

#### Scenario: Reject zero or negative weight
- GIVEN `gross_cents = 1_000`, `tier = FeeTier.RETAIL`, and `weights = (2, 0, 3)` or `(2, -1, 3)`
- WHEN `allocate_payout` is called
- THEN a `ValueError` is raised with a descriptive message

#### Scenario: Large payout exact conservation without floating-point precision loss
- GIVEN `gross_cents = 10**18 + 7`, `tier = FeeTier.SOVEREIGN` (3 bps), and `weights = (1, 2, 3, 4, 5)`
- WHEN `allocate_payout(10**18 + 7, FeeTier.SOVEREIGN, (1, 2, 3, 4, 5))` is called
- THEN `fee_cents + sum(shares_cents) == 10**18 + 7` and `sum(shares_cents) == net_cents`

#### Scenario: Reject unexpected fields on SplitAllocation
- GIVEN a payload with an extra key such as `SplitAllocation(fee_cents=0, net_cents=10, shares_cents=(10,), unexpected=1)`
- WHEN `SplitAllocation` validates the input
- THEN a `pydantic.ValidationError` is raised
