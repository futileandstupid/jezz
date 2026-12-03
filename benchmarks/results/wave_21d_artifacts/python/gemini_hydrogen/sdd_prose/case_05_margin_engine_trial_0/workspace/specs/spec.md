# Margin Engine Specification

## 1. Overview & Target Files

This specification defines a deterministic, integer-exact margin policy evaluation engine for collateralized loan portfolios.

Target files:
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Persona User Stories

- **Risk Analyst**: As a Risk Analyst, I want collateral positions weighted by asset-class-specific basis point (bps) haircuts using exact integer cent arithmetic, so that effective collateral values never suffer from floating-point rounding drift.
- **Margin Operations Engineer**: As a Margin Operations Engineer, I want a configurable `MarginPolicyEvaluator` that classifies portfolios into `HEALTHY`, `WARNING`, or `LIQUIDATE` states with an exact `shortfall_cents` amount, so that downstream margin-call and liquidation workflows act on unambiguous, deterministic thresholds.
- **Platform Integrator**: As a Platform Integrator, I want strongly typed `StrEnum` and `pydantic.BaseModel` contracts with strict validation, so that malformed inputs or out-of-range basis-point parameters fail fast with descriptive errors.

---

## 3. Exact Public Signatures & Data Contracts

### `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field

class AssetClass(StrEnum):
    CASH = "cash"            # 10_000 bps
    TREASURY = "treasury"    # 9_500 bps
    CORP_BOND = "corp_bond"  # 8_000 bps
    EQUITY = "equity"        # 7_000 bps
    CRYPTO = "crypto"        # 4_000 bps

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

### `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import AssetClass, CollateralPosition, MarginSnapshot, MarginStatus

ASSET_WEIGHT_BPS: dict[AssetClass, int] = {
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
}

class MarginPolicyEvaluator:
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None: ...
    def evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot: ...
```

---

## 4. EARS Requirements

1. **Asset Class Weighting**: WHEN calculating effective collateral for a `CollateralPosition`, THE SYSTEM SHALL look up its basis-point weight (`CASH=10_000`, `TREASURY=9_500`, `CORP_BOND=8_000`, `EQUITY=7_000`, `CRYPTO=4_000`) from a lookup table and compute `(p.market_value_cents * bps) // 10_000` using exact integer arithmetic.
2. **Portfolio Aggregation**: WHEN `MarginPolicyEvaluator.evaluate` is called with `positions: tuple[CollateralPosition, ...]`, THE SYSTEM SHALL compute `effective_collateral_cents` as `sum((p.market_value_cents * bps) // 10_000 for p in positions)`, returning `0` when `positions` is empty.
3. **Required Margin & Warning Thresholds**: WHEN `MarginPolicyEvaluator.evaluate` is called with `loan_cents >= 0`, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` and `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer arithmetic.
4. **Shortfall Calculation**: WHEN `effective_collateral_cents` and `required_margin_cents` are computed, THE SYSTEM SHALL set `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
5. **Status Classification**:
   - WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
   - WHEN `required_margin_cents <= effective_collateral_cents < warn`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
   - WHEN `effective_collateral_cents >= warn`, THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.
6. **Evaluator Parameter Validation**: WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside `1..10_000` (inclusive) or `warning_buffer_bps` outside `0..10_000` (inclusive), THE SYSTEM SHALL raise a descriptive `ValueError`.
7. **Input Validation**:
   - WHEN `CollateralPosition` is constructed with `market_value_cents < 0` or unexpected extra fields, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError` (which inherits from `ValueError`).
   - WHEN `MarginPolicyEvaluator.evaluate` is called with `loan_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
8. **Exact Integer Arithmetic**: THE SYSTEM SHALL NOT use floating-point (`float`) arithmetic in any cent, basis-point, or threshold calculation.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio above warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** `positions = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=70_000),)`
- **AND** `loan_cents = 100_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 70_000`, `required_margin_cents == 50_000`, `warn == 60_000`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Portfolio in warning band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** `positions = (CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=75_000),)` (effective: `(75_000 * 7_000) // 10_000 == 52_500`)
- **AND** `loan_cents = 100_000` (`required_margin_cents == 50_000`, `warn == 60_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 52_500`, `required_margin_cents == 50_000`, `shortfall_cents == 0`, and `status == MarginStatus.WARNING`.

#### Scenario: Portfolio below required margin triggers liquidation
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** `positions = (CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000),)` (effective: `(100_000 * 4_000) // 10_000 == 40_000`)
- **AND** `loan_cents = 100_000` (`required_margin_cents == 50_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 40_000`, `required_margin_cents == 50_000`, `shortfall_cents == 10_000`, and `status == MarginStatus.LIQUIDATE`.

#### Scenario: Mixed asset classes with integer floor truncation per position
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=0)`
- **AND** `positions` containing `TREASURY` (`market_value_cents=10_001` -> `(10_001 * 9_500) // 10_000 == 9_500`) and `CORP_BOND` (`market_value_cents=10_001` -> `(10_001 * 8_000) // 10_000 == 8_000`)
- **AND** `loan_cents = 20_000` (`required_margin_cents == 16_000`, `warn == 16_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 17_500`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Zero loan or empty positions edge cases
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)`
- **WHEN** `evaluate((), 0)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.
- **WHEN** `evaluate((), 10_000)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 5_000`, `shortfall_cents == 5_000`, and `status == MarginStatus.LIQUIDATE`.

#### Scenario: Invalid evaluator or evaluation inputs raise ValueError
- **GIVEN** `maintenance_bps` is `0` or `10_001`, or `warning_buffer_bps` is `-1` or `10_001`
- **WHEN** `MarginPolicyEvaluator(maintenance_bps, warning_buffer_bps)` is constructed
- **THEN** a `ValueError` is raised.
- **GIVEN** a valid `MarginPolicyEvaluator`
- **WHEN** `evaluate((), -1)` is called
- **THEN** a `ValueError` is raised.
- **WHEN** `CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=-1)` is constructed
- **THEN** a `ValidationError` (`ValueError`) is raised.
