# Specification: Margin Policy Engine (`margin_engine`)

## 1. Overview

The `margin_engine` package provides deterministic, exact integer-cent collateral valuation and margin-status evaluation for lending and brokerage portfolios. It targets Python 3.14, uses `pydantic.BaseModel` and `enum.StrEnum` for strict data modeling, avoids floating-point arithmetic in all monetary calculations, and uses a lookup table for asset-class collateral weighting.

### Target Files

- `src/margin_engine/contracts.py` — Domain enums and Pydantic data models.
- `src/margin_engine/evaluator.py` — `MarginPolicyEvaluator` and asset-class basis-point lookup table.
- `tests/test_margin_engine.py` — `pytest` unit test suite covering normal flows, boundary conditions, and error handling.

---

## 2. Persona User Stories

### US-1: Collateral Contract Modeling
**As a** risk platform engineer,
**I want** strongly typed enums and Pydantic models for asset classes, collateral positions, margin statuses, and margin snapshots,
**so that** portfolio inputs and evaluation outputs are validated at system boundaries and unexpected or malformed fields are rejected.

### US-2: Exact Integer Collateral Weighting
**As a** margin risk officer,
**I want** each collateral position's market value in integer cents to be weighted by its asset class's basis-point factor using exact integer floor division,
**so that** effective collateral calculations are deterministic, auditable, and free of floating-point rounding drift.

### US-3: Maintenance Margin & Warning Buffer Evaluation
**As a** brokerage operations system,
**I want** to evaluate a portfolio of collateral positions against an outstanding loan amount using configurable maintenance and warning buffer basis-point thresholds,
**so that** accounts are accurately classified as `healthy`, `warning`, or `liquidate` with an exact shortfall amount in cents.

### US-4: Defensive Policy & Input Validation
**As a** compliance engineer,
**I want** invalid policy parameters, negative monetary amounts, and unexpected JSON fields to raise descriptive validation errors,
**so that** misconfigured margin policies or corrupted payloads never silently produce erroneous liquidation decisions.

---

## 3. Public Module, Type, and Function Signatures

### `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class AssetClass(StrEnum):
    CASH = "cash"
    TREASURY = "treasury"
    CORP_BOND = "corp_bond"
    EQUITY = "equity"
    CRYPTO = "crypto"


class MarginStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"


class CollateralPosition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)


class MarginSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

### `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import AssetClass, CollateralPosition, MarginSnapshot, MarginStatus

# Lookup table mapping each AssetClass to its collateral weight in basis points (10_000 bps = 100%).
ASSET_CLASS_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}


class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling

- **REQ-01 (AssetClass Enum):** THE SYSTEM SHALL define `AssetClass(StrEnum)` in `src/margin_engine/contracts.py` with exact members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-02 (MarginStatus Enum):** THE SYSTEM SHALL define `MarginStatus(StrEnum)` in `src/margin_engine/contracts.py` with exact members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-03 (CollateralPosition Model):** THE SYSTEM SHALL define `CollateralPosition(BaseModel)` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `market_value_cents >= 0`.
- **REQ-04 (MarginSnapshot Model):** THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.
- **REQ-05 (Strict Schema Containment):** WHEN unexpected JSON or keyword fields are supplied to `CollateralPosition` or `MarginSnapshot`, THE SYSTEM SHALL reject the input by raising a Pydantic `ValidationError` (`extra="forbid"`).
- **REQ-06 (Non-Negative Market Value):** WHEN `CollateralPosition` is instantiated with `market_value_cents < 0`, THE SYSTEM SHALL reject the input with a `ValidationError`.

### 4.2 Policy Configuration & Validation

- **REQ-07 (Maintenance BPS Range):** WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps < 1` or `maintenance_bps > 10_000` (or a boolean / non-integer value), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08 (Warning Buffer BPS Range):** WHEN `MarginPolicyEvaluator` is initialized with `warning_buffer_bps < 0` or `warning_buffer_bps > 10_000` (or a boolean / non-integer value), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09 (Default Warning Buffer):** WHEN `MarginPolicyEvaluator` is initialized without `warning_buffer_bps`, THE SYSTEM SHALL default `warning_buffer_bps` to `0`.
- **REQ-10 (Non-Negative Loan Validation):** WHEN `evaluate` is called with `loan_cents < 0` (or a boolean / non-integer value), THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Exact Integer Arithmetic & Evaluation Logic

- **REQ-11 (Asset-Class Lookup Table):** THE SYSTEM SHALL resolve each `AssetClass` basis-point weight via a lookup table (`CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, `CRYPTO: 4_000`) rather than an `if/elif` chain.
- **REQ-12 (Effective Collateral Calculation):** WHEN `evaluate(positions, loan_cents)` is invoked, THE SYSTEM SHALL compute `effective_collateral_cents` using exact integer arithmetic as `sum((p.market_value_cents * bps) // 10_000 for p in positions)`, without using `float`.
- **REQ-13 (Required Margin Calculation):** WHEN `evaluate(positions, loan_cents)` is invoked, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` using exact integer arithmetic.
- **REQ-14 (Warning Threshold Calculation):** WHEN `evaluate(positions, loan_cents)` is invoked, THE SYSTEM SHALL compute the warning threshold `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer arithmetic.
- **REQ-15 (Shortfall Calculation):** WHEN `evaluate(positions, loan_cents)` is invoked, THE SYSTEM SHALL compute `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-16 (Liquidation Classification):** IF `effective_collateral_cents < required_margin_cents`, THEN THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-17 (Warning Classification):** IF `required_margin_cents <= effective_collateral_cents < warn`, THEN THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-18 (Healthy Classification):** IF `effective_collateral_cents >= warn`, THEN THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy multi-asset portfolio above warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000))`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called
- **THEN** `effective_collateral_cents` is `50_000 + 70_000 = 120_000`
- **AND** `required_margin_cents` is `(100_000 * 8_000) // 10_000 = 80_000`
- **AND** `warn` threshold is `(100_000 * 9_000) // 10_000 = 90_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`

#### Scenario: Portfolio in warning band between required margin and warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** a single position `(CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=90_000),)`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called
- **THEN** `effective_collateral_cents` is `(90_000 * 9_500) // 10_000 = 85_500`
- **AND** `required_margin_cents` is `80_000` and `warn` is `90_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.WARNING`

#### Scenario: Portfolio below required margin triggers liquidation and shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=7_500, warning_buffer_bps=500)`
- **AND** positions `(CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000), CollateralPosition(symbol="ACME", asset_class=AssetClass.CORP_BOND, market_value_cents=25_000))`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called
- **THEN** `effective_collateral_cents` is `40_000 + 20_000 = 60_000`
- **AND** `required_margin_cents` is `75_000`
- **AND** `shortfall_cents` is `15_000`
- **AND** `status` is `MarginStatus.LIQUIDATE`

#### Scenario: Exact boundary equality at required margin and warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)` and `loan_cents=100_000` (`req=80_000`, `warn=85_000`)
- **WHEN** `effective_collateral_cents` equals `80_000`
- **THEN** `shortfall_cents` is `0` and `status` is `MarginStatus.WARNING`
- **WHEN** `effective_collateral_cents` equals `85_000`
- **THEN** `shortfall_cents` is `0` and `status` is `MarginStatus.HEALTHY`

#### Scenario: Zero warning buffer eliminates warning band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000)` (default `warning_buffer_bps=0`)
- **AND** a position yielding `effective_collateral_cents = 80_000`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req=80_000`, `warn=80_000`)
- **THEN** `shortfall_cents` is `0` and `status` is `MarginStatus.HEALTHY`

#### Scenario: Per-position integer floor division without float drift
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=10_000)`
- **AND** two positions `(CollateralPosition(symbol="A", asset_class=AssetClass.TREASURY, market_value_cents=1), CollateralPosition(symbol="B", asset_class=AssetClass.TREASURY, market_value_cents=1))`
- **WHEN** `evaluate(positions, loan_cents=0)` is called
- **THEN** each position contributes `(1 * 9_500) // 10_000 = 0`, so `effective_collateral_cents` is `0`
- **AND** `required_margin_cents` is `0`, `shortfall_cents` is `0`, and `status` is `MarginStatus.HEALTHY`

#### Scenario: Empty portfolio with zero loan vs positive loan
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **WHEN** `evaluate((), loan_cents=0)` is called
- **THEN** `effective_collateral_cents=0`, `required_margin_cents=0`, `shortfall_cents=0`, `status=MarginStatus.HEALTHY`
- **WHEN** `evaluate((), loan_cents=10_000)` is called
- **THEN** `effective_collateral_cents=0`, `required_margin_cents=5_000`, `shortfall_cents=5_000`, `status=MarginStatus.LIQUIDATE`

#### Scenario: Invalid policy parameters and invalid inputs raise errors
- **GIVEN** invalid constructor parameters `maintenance_bps=0`, `maintenance_bps=10_001`, `warning_buffer_bps=-1`, or `warning_buffer_bps=10_001`
- **WHEN** `MarginPolicyEvaluator(...)` is instantiated
- **THEN** a descriptive `ValueError` is raised
- **WHEN** `evaluate(positions, loan_cents=-1)` is called
- **THEN** a descriptive `ValueError` is raised
- **WHEN** `CollateralPosition` is instantiated with `market_value_cents=-1` or an unexpected extra field
- **THEN** a Pydantic `ValidationError` is raised
