# Specification: Margin Policy Engine (`margin_engine`)

## 1. Overview

This specification defines the contracts and policy evaluation engine for computing collateralized margin requirements, effective collateral value after asset-class haircuts, margin shortfall, and account margin status using exact integer arithmetic in cents and basis points (bps).

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

### Governance Constraints
- **Python Version**: Python 3.14 with explicit type annotations on all public and internal functions and methods.
- **Data Modeling**: Use `enum.StrEnum` for enumerations and `pydantic.BaseModel` (rejecting unexpected extra fields) for structured data models.
- **Exact Arithmetic**: Use strictly integer arithmetic (`int`, floor division `//`) for all cent and basis-point calculations; never use `float`.
- **Control Flow & Cohesion**: Use a lookup table mapping `AssetClass` to collateral weight basis points rather than long `if/elif` chains, and keep each class focused on a single responsibility.
- **Fault Handling**: Raise descriptive `ValueError` (or Pydantic `ValidationError`, a subclass of `ValueError`) on invalid inputs; never silently swallow exceptions.

---

## 2. Public API & Exact Signatures

### 2.1 `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field

class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps (100.00%)
    TREASURY = "treasury"    #  9_500 bps ( 95.00%)
    CORP_BOND = "corp_bond"  #  8_000 bps ( 80.00%)
    EQUITY = "equity"        #  7_000 bps ( 70.00%)
    CRYPTO = "crypto"        #  4_000 bps ( 40.00%)

class MarginStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"

class CollateralPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)

class MarginSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

### 2.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import AssetClass, CollateralPosition, MarginSnapshot, MarginStatus

class MarginPolicyEvaluator:
    def __init__(
        self,
        maintenance_bps: int,
        warning_buffer_bps: int = 0,
    ) -> None: ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

#### Asset Class Weight Schedule (Basis Points)
| `AssetClass` | String Value | Weight (`bps`) |
| --- | --- | --- |
| `AssetClass.CASH` | `"cash"` | `10_000` |
| `AssetClass.TREASURY` | `"treasury"` | `9_500` |
| `AssetClass.CORP_BOND` | `"corp_bond"` | `8_000` |
| `AssetClass.EQUITY` | `"equity"` | `7_000` |
| `AssetClass.CRYPTO` | `"crypto"` | `4_000` |

#### Evaluation Formulas (Exact Integer Arithmetic)
- `effective_collateral_cents = sum((p.market_value_cents * bps) // 10_000 for p in positions)`
- `required_margin_cents = (loan_cents * maintenance_bps) // 10_000`
- `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`
- `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`
- `status`:
  - `MarginStatus.LIQUIDATE` if `effective_collateral_cents < required_margin_cents`
  - `MarginStatus.WARNING` if `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`
  - `MarginStatus.HEALTHY` otherwise (`effective_collateral_cents >= warning_threshold_cents`)

---

## 3. Persona User Stories

### Story 1: Typed Margin Contracts
As a **Risk Platform Engineer**, I want strongly typed Pydantic models and `StrEnum` definitions for asset classes, collateral positions, margin statuses, and margin snapshots, so that upstream and downstream services exchange validated, schema-strict margin data.

### Story 2: Exact Haircut Valuation & Margin Evaluation
As a **Prime Brokerage Risk Officer**, I want collateral positions to be weighted by asset-class basis points and compared against maintenance and warning thresholds using exact integer cent arithmetic, so that margin calls and liquidations never suffer from floating-point rounding drift.

### Story 3: Early Warning Buffer & Liquidation Classification
As a **Margin Operations Analyst**, I want configurable maintenance margin and warning buffer thresholds in basis points, so that accounts approaching maintenance requirements trigger a `warning` status before crossing into `liquidate`.

### Story 4: Defensive Input Validation
As a **Risk Platform Engineer**, I want invalid policy parameters, negative monetary values, and unexpected JSON fields to be rejected immediately with descriptive `ValueError` exceptions, so that malformed inputs cannot corrupt risk calculations.

---

## 4. EARS Requirements

### 4.1 Contracts (`src/margin_engine/contracts.py`)
- **REQ-01**: THE SYSTEM SHALL define `AssetClass(StrEnum)` with members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-02**: THE SYSTEM SHALL define `MarginStatus(StrEnum)` with members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-03**: THE SYSTEM SHALL define `CollateralPosition(BaseModel)` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `>= 0`.
- **REQ-04**: WHEN `CollateralPosition` is instantiated with `market_value_cents < 0` or an unexpected extra field, THE SYSTEM SHALL raise a validation error (`ValueError`).
- **REQ-05**: THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.
- **REQ-06**: WHEN `MarginSnapshot` is instantiated with an unexpected extra field, THE SYSTEM SHALL raise a validation error (`ValueError`).

### 4.2 Policy Configuration (`src/margin_engine/evaluator.py`)
- **REQ-07**: WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside the inclusive range `1..10_000` (or non-integer such as `bool`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-08**: WHEN `MarginPolicyEvaluator` is initialized with `warning_buffer_bps` outside the inclusive range `0..10_000` (or non-integer such as `bool`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-09**: WHEN `warning_buffer_bps` is omitted during `MarginPolicyEvaluator` initialization, THE SYSTEM SHALL default `warning_buffer_bps` to `0`.

### 4.3 Evaluation Logic (`MarginPolicyEvaluator.evaluate`)
- **REQ-10**: WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0` (or non-integer such as `bool`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-11**: WHEN `evaluate(positions, loan_cents)` is called with valid inputs, THE SYSTEM SHALL compute each position's effective collateral contribution as `(p.market_value_cents * bps) // 10_000` using a lookup table mapping `AssetClass` to its basis-point weight (`CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, `CRYPTO: 4_000`), and sum all contributions into `effective_collateral_cents`.
- **REQ-12**: WHEN `evaluate(positions, loan_cents)` is called with an empty `positions` tuple, THE SYSTEM SHALL compute `effective_collateral_cents = 0`.
- **REQ-13**: WHEN `evaluate(positions, loan_cents)` is called, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` and `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer arithmetic without `float`.
- **REQ-14**: WHEN `evaluate(positions, loan_cents)` is called, THE SYSTEM SHALL compute `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-15**: WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL return `MarginStatus.LIQUIDATE`.
- **REQ-16**: WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL return `MarginStatus.WARNING`.
- **REQ-17**: WHEN `effective_collateral_cents >= warning_threshold_cents`, THE SYSTEM SHALL return `MarginStatus.HEALTHY`.

---

## 5. Acceptance Scenarios

#### Scenario: Mixed portfolio evaluates to HEALTHY with exact per-position integer haircuts
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `((CASH, 10_000), (TREASURY, 10_000), (CORP_BOND, 10_000), (EQUITY, 10_000), (CRYPTO, 10_000))` cents
- **AND** `loan_cents = 50_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `10_000 + 9_500 + 8_000 + 7_000 + 4_000 = 38_500`
- **AND** `required_margin_cents` is `(50_000 * 5_000) // 10_000 = 25_000`
- **AND** warning threshold is `(50_000 * 6_000) // 10_000 = 30_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`

#### Scenario: Effective collateral between required margin and warning threshold evaluates to WARNING
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a single `EQUITY` position with `market_value_cents = 40_000` (`eff = 28_000`)
- **AND** `loan_cents = 50_000` (`req = 25_000`, `warn = 30_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `28_000`
- **AND** `required_margin_cents` is `25_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.WARNING`

#### Scenario: Effective collateral below required margin evaluates to LIQUIDATE with exact shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a single `CRYPTO` position with `market_value_cents = 50_000` (`eff = 20_000`)
- **AND** `loan_cents = 50_000` (`req = 25_000`, `warn = 30_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `20_000`
- **AND** `required_margin_cents` is `25_000`
- **AND** `shortfall_cents` is `5_000`
- **AND** `status` is `MarginStatus.LIQUIDATE`

#### Scenario: Boundary equality at required margin and warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)` and `loan_cents = 20_000` (`req = 10_000`, `warn = 12_000`)
- **WHEN** `effective_collateral_cents == 10_000` (`eff == req < warn`)
- **THEN** `status` is `MarginStatus.WARNING` and `shortfall_cents` is `0`
- **WHEN** `effective_collateral_cents == 12_000` (`eff == warn`)
- **THEN** `status` is `MarginStatus.HEALTHY` and `shortfall_cents` is `0`

#### Scenario: Default warning_buffer_bps of 0 eliminates WARNING band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)` (default `warning_buffer_bps=0`) and `loan_cents = 20_000` (`req = 10_000`, `warn = 10_000`)
- **WHEN** `effective_collateral_cents == 10_000`
- **THEN** `status` is `MarginStatus.HEALTHY` and `shortfall_cents` is `0`
- **WHEN** `effective_collateral_cents == 9_999`
- **THEN** `status` is `MarginStatus.LIQUIDATE` and `shortfall_cents` is `1`

#### Scenario: Integer floor truncation per position is strictly preserved
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=0)`
- **AND** two `TREASURY` positions each with `market_value_cents = 1` (`(1 * 9_500) // 10_000 == 0` each)
- **AND** `loan_cents = 100` (`req = (100 * 3_333) // 10_000 = 33`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `0` (not `1` from summing before division)
- **AND** `required_margin_cents` is `33`
- **AND** `shortfall_cents` is `33`
- **AND** `status` is `MarginStatus.LIQUIDATE`

#### Scenario: Zero loan and empty positions evaluate to HEALTHY
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)`
- **AND** `positions = ()` and `loan_cents = 0`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `0`, `required_margin_cents` is `0`, `shortfall_cents` is `0`, and `status` is `MarginStatus.HEALTHY`

#### Scenario: Invalid policy parameters, negative values, and extra fields raise ValueError
- **GIVEN** invalid inputs:
  - `MarginPolicyEvaluator(maintenance_bps=0)` or `MarginPolicyEvaluator(maintenance_bps=10_001)`
  - `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)` or `warning_buffer_bps=10_001`
  - `evaluator.evaluate((), loan_cents=-1)`
  - `CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=-1)`
  - `CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100, unexpected=True)`
  - `MarginSnapshot(effective_collateral_cents=0, required_margin_cents=0, shortfall_cents=0, status=MarginStatus.HEALTHY, extra_field=1)`
- **WHEN** each invalid operation is executed
- **THEN** a `ValueError` (or Pydantic `ValidationError`) is raised
