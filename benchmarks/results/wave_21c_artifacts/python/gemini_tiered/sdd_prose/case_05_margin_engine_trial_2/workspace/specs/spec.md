# Specification: Margin Policy Engine (`margin_engine`)

## 1. Overview

The Margin Policy Engine computes exact, integer-cent collateral valuations and margin health statuses for multi-asset collateralized loan portfolios. It adheres to Python 3.14 typing standards, Pydantic v2 strict data modeling, lookup-table haircut resolution, and exact integer arithmetic without floating-point operations.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Persona User Stories

### US-1: Collateral Contract Definition
As a Risk Engineer, I want strongly typed domain contracts for asset classes, collateral positions, margin statuses, and evaluation snapshots, so that downstream clearing and reporting services exchange validated, immutable-by-convention financial records without unexpected fields or negative valuations.

### US-2: Exact Haircut Valuation & Margin Evaluation
As a Margin Operations Analyst, I want to evaluate a portfolio of collateral positions against a loan balance using asset-class basis-point weights and configurable maintenance and warning thresholds, so that I obtain deterministic integer-cent effective collateral, required margin, shortfall, and margin status.

### US-3: Threshold & Boundary Governance
As a Risk Policy Administrator, I want invalid policy parameters (out-of-range basis points) and invalid runtime inputs (negative loan amounts or negative collateral values) to fail fast with descriptive errors, so that misconfigured policies never silently misclassify accounts.

---

## 3. Public Module, Type, and Function Signatures

### 3.1 `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"          # 10_000 bps
    TREASURY = "treasury"  #  9_500 bps
    CORP_BOND = "corp_bond"#  8_000 bps
    EQUITY = "equity"      #  7_000 bps
    CRYPTO = "crypto"      #  4_000 bps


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

### 3.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

ASSET_CLASS_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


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

---

## 4. EARS Requirements

### 4.1 Contracts & Data Validation
- **REQ-01**: THE SYSTEM SHALL define `AssetClass(StrEnum)` with exact members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-02**: THE SYSTEM SHALL define `MarginStatus(StrEnum)` with exact members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-03**: THE SYSTEM SHALL define `CollateralPosition(BaseModel)` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `market_value_cents >= 0`, rejecting unexpected extra fields.
- **REQ-04**: WHEN a `CollateralPosition` is constructed with `market_value_cents < 0` or unexpected fields, THE SYSTEM SHALL raise a Pydantic `ValidationError` (a subclass of `ValueError`).
- **REQ-05**: THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`, rejecting unexpected extra fields.

### 4.2 Policy Configuration & Lookup Table
- **REQ-06**: THE SYSTEM SHALL map each `AssetClass` to its collateral weight in basis points via a lookup table (without `if/elif` chains): `CASH -> 10_000`, `TREASURY -> 9_500`, `CORP_BOND -> 8_000`, `EQUITY -> 7_000`, `CRYPTO -> 4_000`.
- **REQ-07**: WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps < 1` or `maintenance_bps > 10_000` (or a boolean/non-integer), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08**: WHEN `MarginPolicyEvaluator` is initialized with `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` (or a boolean/non-integer), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09**: WHERE `warning_buffer_bps` is omitted on `MarginPolicyEvaluator(...)`, THE SYSTEM SHALL default `warning_buffer_bps` to `0`.

### 4.3 Exact Integer Arithmetic & Margin Evaluation
- **REQ-10**: WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0` (or a boolean/non-integer), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11**: WHEN `evaluate(positions, loan_cents)` computes effective collateral, THE SYSTEM SHALL use exact integer floor division per position and sum the results: `eff = sum((p.market_value_cents * bps) // 10_000 for p in positions)` with no floating-point arithmetic.
- **REQ-12**: WHEN `evaluate(positions, loan_cents)` computes required margin and warning threshold, THE SYSTEM SHALL use exact integer floor division: `req = (loan_cents * maintenance_bps) // 10_000` and `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`.
- **REQ-13**: WHEN `evaluate(positions, loan_cents)` computes shortfall, THE SYSTEM SHALL set `shortfall_cents = max(0, req - eff)`.
- **REQ-14**: IF `eff < req`, THEN THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-15**: IF `req <= eff < warn`, THEN THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-16**: IF `eff >= warn` (including when `warning_buffer_bps == 0` and `eff >= req`), THEN THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.

### 4.4 Verification
- **REQ-17**: THE SYSTEM SHALL include `pytest` unit tests in `tests/test_margin_engine.py` verifying all asset class weights, integer floor truncation, `HEALTHY`/`WARNING`/`LIQUIDATE` transitions, boundary equalities (`eff == req`, `eff == warn`), zero-loan/empty-position portfolios, and invalid input rejection.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy multi-asset collateral portfolio
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000))`
- **AND** `loan_cents = 200_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 170_000` (`100_000 + 70_000`)
- **AND** `required_margin_cents == 100_000`
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY` (since `170_000 >= 120_000`).

#### Scenario: Warning zone between maintenance and warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_500)`
- **AND** positions `(CollateralPosition(symbol="UST10Y", asset_class=AssetClass.TREASURY, market_value_cents=100_000),)`
- **AND** `loan_cents = 160_000` (`req = 80_000`, `warn = 104_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 95_000`
- **AND** `required_margin_cents == 80_000`
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.WARNING` (since `80_000 <= 95_000 < 104_000`).

#### Scenario: Liquidation zone with positive shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** positions `(CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000), CollateralPosition(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=25_000))`
- **AND** `loan_cents = 100_000` (`req = 80_000`, `warn = 85_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 60_000` (`40_000 + 20_000`)
- **AND** `required_margin_cents == 80_000`
- **AND** `shortfall_cents == 20_000`
- **AND** `status == MarginStatus.LIQUIDATE`.

#### Scenario: Exact integer floor division per position
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** two positions each with `asset_class=AssetClass.TREASURY` and `market_value_cents=1`
- **AND** `loan_cents = 1`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** each position contributes `(1 * 9_500) // 10_000 == 0` so `effective_collateral_cents == 0`
- **AND** `required_margin_cents == (1 * 5_000) // 10_000 == 0`
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`.

#### Scenario: Boundary equalities at required and warning thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)` and `loan_cents = 100_000` (`req = 50_000`, `warn = 60_000`)
- **WHEN** `eff == 50_000` (`eff == req`)
- **THEN** `shortfall_cents == 0` and `status == MarginStatus.WARNING`
- **WHEN** `eff == 60_000` (`eff == warn`)
- **THEN** `shortfall_cents == 0` and `status == MarginStatus.HEALTHY`
- **WHEN** `warning_buffer_bps == 0` and `eff == 50_000` (`eff == req == warn`)
- **THEN** `shortfall_cents == 0` and `status == MarginStatus.HEALTHY`.

#### Scenario: Empty portfolio with zero vs positive loan
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)` and `positions = ()`
- **WHEN** `evaluate(positions, loan_cents=0)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`
- **WHEN** `evaluate(positions, loan_cents=10_000)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 5_000`, `shortfall_cents == 5_000`, and `status == MarginStatus.LIQUIDATE`.

#### Scenario: Invalid configuration and input rejection
- **GIVEN** invalid parameters
- **WHEN** `MarginPolicyEvaluator(maintenance_bps=0)` or `MarginPolicyEvaluator(maintenance_bps=10_001)` is constructed
- **THEN** a `ValueError` is raised
- **WHEN** `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)` or `warning_buffer_bps=10_001` is constructed
- **THEN** a `ValueError` is raised
- **WHEN** `evaluator.evaluate((), loan_cents=-1)` is called
- **THEN** a `ValueError` is raised
- **WHEN** `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)` or `CollateralPosition(..., unexpected=1)` is constructed
- **THEN** a `ValidationError` is raised.
