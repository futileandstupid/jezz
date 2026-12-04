# Specification: Margin Engine

## 1. Overview & Target Files

This specification defines the **Margin Engine**, a deterministic, integer-exact collateral and margin policy evaluation module targeting Python 3.14.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Persona User Stories

1. **Risk Officer — Collateral Haircut Modeling**
   As a Risk Officer, I want collateral positions classified by `AssetClass` with deterministic basis-point (bps) weights and non-negative integer cent valuations, so that effective collateral is computed without floating-point rounding drift.

2. **Portfolio Margin Engine — Policy Evaluation**
   As a Margin Engine service, I want to evaluate a tuple of `CollateralPosition` records against a `loan_cents` obligation using configurable `maintenance_bps` and `warning_buffer_bps` thresholds, so that accounts are accurately classified as `HEALTHY`, `WARNING`, or `LIQUIDATE` with exact `shortfall_cents`.

3. **Platform Engineer — Input Validation & Auditability**
   As a Platform Engineer, I want strict schema validation and explicit `ValueError` exceptions on out-of-range parameters or unexpected fields, so that invalid financial inputs fail fast and never corrupt downstream risk state.

---

## 3. Exact Public Signatures & Contracts

### 3.1 `src/margin_engine/contracts.py`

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

#### Asset Class Basis-Point Lookup Table
- `AssetClass.CASH`: `10_000` bps (100.00%)
- `AssetClass.TREASURY`: `9_500` bps (95.00%)
- `AssetClass.CORP_BOND`: `8_000` bps (80.00%)
- `AssetClass.EQUITY`: `7_000` bps (70.00%)
- `AssetClass.CRYPTO`: `4_000` bps (40.00%)

### 3.2 `src/margin_engine/evaluator.py`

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

- `maintenance_bps`: `int` constrained to `1 <= maintenance_bps <= 10_000`.
- `warning_buffer_bps`: `int = 0` constrained to `0 <= warning_buffer_bps <= 10_000`.
- `loan_cents`: `int` constrained to `loan_cents >= 0`.

---

## 4. EARS Requirements

### Collateral & Contract Validation
- **REQ-01:** WHEN a `CollateralPosition` is instantiated, THE SYSTEM SHALL require `symbol` (`str`), `asset_class` (`AssetClass`), and `market_value_cents` (`int >= 0`), and SHALL reject negative `market_value_cents` or unexpected extra fields.
- **REQ-02:** WHEN `MarginSnapshot` is instantiated, THE SYSTEM SHALL store `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`, rejecting unexpected extra fields.
- **REQ-03:** WHEN resolving the collateral weight for an `AssetClass`, THE SYSTEM SHALL use a lookup table mapping `CASH -> 10_000`, `TREASURY -> 9_500`, `CORP_BOND -> 8_000`, `EQUITY -> 7_000`, and `CRYPTO -> 4_000`.

### Evaluator Initialization & Input Bounds
- **REQ-04:** WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside `1..10_000` (inclusive), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-05:** WHEN `MarginPolicyEvaluator` is initialized with `warning_buffer_bps` outside `0..10_000` (inclusive), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-06:** WHEN `evaluate` is called with `loan_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Exact Integer Margin Arithmetic & Status Classification
- **REQ-07:** WHEN `evaluate` computes effective collateral, THE SYSTEM SHALL calculate `eff = sum((p.market_value_cents * bps) // 10_000 for p in positions)` using exact integer arithmetic with no floating-point operations.
- **REQ-08:** WHEN `evaluate` computes margin thresholds, THE SYSTEM SHALL calculate `req = (loan_cents * maintenance_bps) // 10_000` and `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer arithmetic.
- **REQ-09:** WHEN `evaluate` computes shortfall, THE SYSTEM SHALL set `shortfall_cents = max(0, req - eff)`.
- **REQ-10:** WHEN `eff < req`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-11:** WHEN `req <= eff < warn`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-12:** WHEN `eff >= warn` (including when `warning_buffer_bps == 0` and `eff == req`), THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio above warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000),)`
- **AND** `loan_cents = 100_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 100_000`, `required_margin_cents == 50_000`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Warning state between required margin and warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)` (so `req = 50_000`, `warn = 60_000` for `loan_cents = 100_000`)
- **AND** a position `CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=80_000)` (effective = `(80_000 * 7_000) // 10_000 = 56_000`)
- **WHEN** `evaluate((position,), 100_000)` is called
- **THEN** `effective_collateral_cents == 56_000`, `required_margin_cents == 50_000`, `shortfall_cents == 0`, and `status == MarginStatus.WARNING`.

#### Scenario: Liquidation state with positive shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)`
- **AND** a position `CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000)` (effective = `40_000`)
- **AND** `loan_cents = 100_000` (`req = 50_000`)
- **WHEN** `evaluate((position,), loan_cents)` is called
- **THEN** `effective_collateral_cents == 40_000`, `required_margin_cents == 50_000`, `shortfall_cents == 10_000`, and `status == MarginStatus.LIQUIDATE`.

#### Scenario: Boundary equality with zero warning buffer
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** effective collateral equals `required_margin_cents` (`eff == req == warn`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `shortfall_cents == 0` and `status == MarginStatus.HEALTHY`.

#### Scenario: Mixed asset classes and integer floor truncation
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000)`
- **AND** positions spanning `CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, and `CRYPTO` with odd cent values that do not divide evenly by `10_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** each position's contribution is floor-divided by `10_000` individually before summing, with exact integer results.

#### Scenario: Empty positions and zero loan
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **WHEN** `evaluate((), 0)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Invalid evaluator configuration or negative loan
- **GIVEN** `maintenance_bps = 0` or `maintenance_bps = 10_001` or `warning_buffer_bps = -1` or `warning_buffer_bps = 10_001`
- **WHEN** `MarginPolicyEvaluator` is instantiated
- **THEN** a `ValueError` is raised.
- **AND WHEN** `evaluate((), -1)` is called on a valid evaluator
- **THEN** a `ValueError` is raised.
