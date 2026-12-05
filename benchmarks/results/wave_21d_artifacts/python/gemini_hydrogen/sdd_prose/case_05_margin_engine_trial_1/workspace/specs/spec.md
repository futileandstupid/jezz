# Margin Engine Specification

## Overview

This specification defines the `margin_engine` package for evaluating collateralized loan margin health using exact integer basis-point arithmetic.

Target files:
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

## Persona User Stories

### Story 1: Collateral Haircut & Contract Modeling
**As a** Risk Engineer,
**I want** strongly typed Pydantic models and `StrEnum` definitions for asset classes, margin statuses, collateral positions, and margin snapshots,
**so that** downstream margin evaluations enforce strict schema validation and exact integer cent representation.

### Story 2: Deterministic Margin Policy Evaluation
**As a** Portfolio Risk Officer,
**I want** a `MarginPolicyEvaluator` that computes effective collateral, required margin, warning thresholds, shortfall, and margin status using exact integer floor division,
**so that** margin calls and liquidation triggers are deterministic and free from floating-point rounding drift.

### Story 3: Boundary & Input Validation
**As a** Platform Reliability Engineer,
**I want** invalid basis-point parameters, negative monetary values, and unexpected fields to be rejected with descriptive errors,
**so that** malformed inputs never silently corrupt risk calculations.

## Exact Public Module, Type, and Function Signatures

### `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field

class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps
    TREASURY = "treasury"    #  9_500 bps
    CORP_BOND = "corp_bond"  #  8_000 bps
    EQUITY = "equity"        #  7_000 bps
    CRYPTO = "crypto"        #  4_000 bps

class MarginStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    LIQUIDATE = "liquidate"

class CollateralPosition(BaseModel):
    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)

class MarginSnapshot(BaseModel):
    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

### `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import CollateralPosition, MarginSnapshot

class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...
    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot: ...
```

## EARS Requirements

### Requirement 1: Asset Class Haircut Weights
- **WHEN** effective collateral is calculated for a `CollateralPosition`, **THE SYSTEM SHALL** apply the asset class weight in basis points via a lookup mapping: `CASH` = `10_000`, `TREASURY` = `9_500`, `CORP_BOND` = `8_000`, `EQUITY` = `7_000`, and `CRYPTO` = `4_000`.

### Requirement 2: Exact Integer Arithmetic
- **WHEN** `MarginPolicyEvaluator.evaluate` computes effective collateral, required margin, or warning threshold, **THE SYSTEM SHALL** use exact integer arithmetic (`(value * bps) // 10_000`) and **SHALL NOT** use floating-point arithmetic (`float`).
- **WHEN** multiple `CollateralPosition` items are provided, **THE SYSTEM SHALL** compute effective collateral as `sum((p.market_value_cents * bps) // 10_000 for p in positions)`.

### Requirement 3: Margin Thresholds & Shortfall
- **WHEN** `evaluate` is invoked with `loan_cents`, **THE SYSTEM SHALL** compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000`.
- **WHEN** `evaluate` computes the warning threshold, **THE SYSTEM SHALL** compute `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`.
- **WHEN** `evaluate` computes `shortfall_cents`, **THE SYSTEM SHALL** return `max(0, required_margin_cents - effective_collateral_cents)`.

### Requirement 4: Margin Status Classification
- **WHEN** `effective_collateral_cents < required_margin_cents`, **THE SYSTEM SHALL** set `status` to `MarginStatus.LIQUIDATE`.
- **WHEN** `required_margin_cents <= effective_collateral_cents < warn`, **THE SYSTEM SHALL** set `status` to `MarginStatus.WARNING`.
- **WHEN** `effective_collateral_cents >= warn`, **THE SYSTEM SHALL** set `status` to `MarginStatus.HEALTHY`.

### Requirement 5: Input Validation & Fault Handling
- **WHEN** `CollateralPosition` is instantiated with `market_value_cents < 0` or unexpected extra fields, **THE SYSTEM SHALL** raise a validation error.
- **WHEN** `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside `1..10_000` or `warning_buffer_bps` outside `0..10_000`, **THE SYSTEM SHALL** raise a descriptive `ValueError`.
- **WHEN** `MarginPolicyEvaluator.evaluate` is called with `loan_cents < 0`, **THE SYSTEM SHALL** raise a descriptive `ValueError`.

## Acceptance Scenarios

#### Scenario: Healthy portfolio with mixed collateral classes
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=50_000))`
- **AND** `loan_cents = 150_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `100_000 + 35_000 = 135_000`
- **AND** `required_margin_cents` is `(150_000 * 5_000) // 10_000 = 75_000`
- **AND** `warn` is `(150_000 * 6_000) // 10_000 = 90_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`.

#### Scenario: Warning zone when effective collateral is between required and warning thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a position `(CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=200_000),)` (effective = `80_000`)
- **AND** `loan_cents = 150_000` (`req = 75_000`, `warn = 90_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `80_000`
- **AND** `required_margin_cents` is `75_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.WARNING`.

#### Scenario: Liquidation triggered when effective collateral is below required margin
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a position `(CollateralPosition(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=50_000),)` (effective = `40_000`)
- **AND** `loan_cents = 100_000` (`req = 80_000`, `warn = 85_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `40_000`
- **AND** `required_margin_cents` is `80_000`
- **AND** `shortfall_cents` is `40_000`
- **AND** `status` is `MarginStatus.LIQUIDATE`.

#### Scenario: Exact boundary equality with zero warning buffer and zero loan
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** empty positions `()` and `loan_cents = 0`
- **WHEN** `evaluate((), 0)` is called
- **THEN** `effective_collateral_cents` is `0`, `required_margin_cents` is `0`, `shortfall_cents` is `0`, and `status` is `MarginStatus.HEALTHY`.

#### Scenario: Invalid evaluator configuration or negative loan
- **GIVEN** `maintenance_bps = 0` or `maintenance_bps = 10_001` or `warning_buffer_bps = -1` or `warning_buffer_bps = 10_001`
- **WHEN** `MarginPolicyEvaluator` is instantiated
- **THEN** a `ValueError` is raised
- **AND GIVEN** a valid `MarginPolicyEvaluator` and `loan_cents = -1`
- **WHEN** `evaluate((), -1)` is called
- **THEN** a `ValueError` is raised.
