# Specification: Margin Policy Evaluation Engine (`margin_engine`)

## 1. Overview

This specification defines the contracts and evaluation engine for computing collateralized loan margin health using exact integer basis-point arithmetic. The system computes effective collateral across heterogeneous asset classes, determines required maintenance margin and warning thresholds, calculates margin shortfall, and classifies account margin status.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

### Governance Constraints
- **Python Version**: Python 3.14 with explicit type annotations on all public and private functions/methods.
- **Data Modeling**: `pydantic.BaseModel` with `extra="forbid"` (strict field containment) and `enum.StrEnum`.
- **Exact Arithmetic**: Exclusively integer arithmetic (`int`, floor division `// 10_000`); floating-point (`float`) MUST NOT be used for monetary cent or basis-point calculations.
- **Control Flow**: Asset class advance rates MUST be resolved via a constant lookup table (`dict[AssetClass, int]` / `Mapping[AssetClass, int]`) rather than `if/elif` chains.
- **Error Handling**: Invalid inputs MUST raise descriptive `ValueError` (or Pydantic `ValidationError`, which subclasses `ValueError`).

---

## 2. User Stories

### US-1: Collateral Valuation with Asset-Class Haircuts
**As a** risk engineer,  
**I want** collateral positions to be valued using standardized integer basis-point advance rates per asset class,  
**so that** effective collateral is deterministically computed without floating-point rounding drift.

### US-2: Margin Status Classification & Shortfall Reporting
**As a** margin operations analyst,  
**I want** the engine to evaluate a portfolio of collateral positions against a loan balance and classify the account as `healthy`, `warning`, or `liquidate` alongside the exact shortfall in cents,  
**so that** automated margin calls and liquidation workflows trigger accurately.

### US-3: Configurable Maintenance & Warning Thresholds
**As a** risk policy administrator,  
**I want** to configure maintenance margin requirements (`1..10_000` bps) and an optional warning buffer (`0..10_000` bps),  
**so that** different lending products can enforce tailored risk tolerances.

### US-4: Strict Input Validation & Contract Integrity
**As a** platform security engineer,  
**I want** all data models and evaluator methods to reject negative monetary values, out-of-range basis points, invalid asset classes, and unexpected JSON fields,  
**so that** malformed payloads cannot silently corrupt margin decisions.

---

## 3. Public Module, Type, and Function Signatures

### 3.1 `src/margin_engine/contracts.py`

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

### 3.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import AssetClass, CollateralPosition, MarginSnapshot, MarginStatus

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

### 4.1 Contracts & Data Models (`src/margin_engine/contracts.py`)
- **REQ-01**: THE SYSTEM SHALL define `AssetClass(StrEnum)` with exact members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-02**: THE SYSTEM SHALL define `MarginStatus(StrEnum)` with exact members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-03**: THE SYSTEM SHALL define `CollateralPosition(BaseModel)` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `market_value_cents >= 0`.
- **REQ-04**: WHEN a `CollateralPosition` or `MarginSnapshot` is instantiated or deserialized with unexpected/extra fields, THE SYSTEM SHALL reject the payload with a Pydantic `ValidationError` (`extra="forbid"`).
- **REQ-05**: WHEN a `CollateralPosition` is instantiated with `market_value_cents < 0`, THE SYSTEM SHALL raise a `ValidationError`.
- **REQ-06**: THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.

### 4.2 Policy Configuration (`src/margin_engine/evaluator.py`)
- **REQ-07**: THE SYSTEM SHALL validate `maintenance_bps` in `MarginPolicyEvaluator.__init__` such that `1 <= maintenance_bps <= 10_000` (and reject `bool` values); IF `maintenance_bps` is outside `1..10_000`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08**: THE SYSTEM SHALL validate `warning_buffer_bps` (default `0`) in `MarginPolicyEvaluator.__init__` such that `0 <= warning_buffer_bps <= 10_000` (and reject `bool` values); IF `warning_buffer_bps` is outside `0..10_000`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09**: THE SYSTEM SHALL map each `AssetClass` to its exact integer basis-point advance rate using a lookup table: `CASH -> 10_000`, `TREASURY -> 9_500`, `CORP_BOND -> 8_000`, `EQUITY -> 7_000`, `CRYPTO -> 4_000`.

### 4.3 Evaluation Arithmetic & Status Classification
- **REQ-10**: WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0` (or a `bool`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11**: WHEN `evaluate(positions, loan_cents)` is called with valid inputs, THE SYSTEM SHALL compute `effective_collateral_cents` using exact integer arithmetic as `sum((p.market_value_cents * bps) // 10_000 for p in positions)`, applying floor division per position before summing.
- **REQ-12**: WHEN `evaluate(positions, loan_cents)` is called with valid inputs, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` using exact integer arithmetic.
- **REQ-13**: WHEN `evaluate(positions, loan_cents)` is called with valid inputs, THE SYSTEM SHALL compute the warning threshold as `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer arithmetic.
- **REQ-14**: WHEN `evaluate(positions, loan_cents)` is called with valid inputs, THE SYSTEM SHALL compute `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-15**: IF `effective_collateral_cents < required_margin_cents`, THEN THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-16**: IF `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THEN THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-17**: IF `effective_collateral_cents >= warning_threshold_cents`, THEN THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.
- **REQ-18**: THE SYSTEM SHALL NEVER use floating-point (`float`) arithmetic in any monetary or basis-point calculation.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio across all five asset classes
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions:
  - `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000)` -> `(10_000 * 10_000) // 10_000 = 10_000`
  - `CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_000)` -> `(10_000 * 9_500) // 10_000 = 9_500`
  - `CollateralPosition(symbol="IGB", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000)` -> `(10_000 * 8_000) // 10_000 = 8_000`
  - `CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=10_000)` -> `(10_000 * 7_000) // 10_000 = 7_000`
  - `CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=10_000)` -> `(10_000 * 4_000) // 10_000 = 4_000`
- **WHEN** `evaluate(positions, loan_cents=50_000)` is invoked
- **THEN** `effective_collateral_cents == 38_500`
- **AND** `required_margin_cents == 25_000` (`(50_000 * 5_000) // 10_000`)
- **AND** `warning_threshold_cents == 30_000` (`(50_000 * 6_000) // 10_000`)
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Warning band classification with zero shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a single position `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=27_500)`
- **WHEN** `evaluate(positions, loan_cents=50_000)` is invoked (`req = 25_000`, `warn = 30_000`)
- **THEN** `effective_collateral_cents == 27_500`
- **AND** `required_margin_cents == 25_000`
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.WARNING`

#### Scenario: Liquidation classification with positive shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a single position `CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=50_000)` (`eff = 20_000`)
- **WHEN** `evaluate(positions, loan_cents=50_000)` is invoked (`req = 25_000`)
- **THEN** `effective_collateral_cents == 20_000`
- **AND** `required_margin_cents == 25_000`
- **AND** `shortfall_cents == 5_000`
- **AND** `status == MarginStatus.LIQUIDATE`

#### Scenario: Exact boundary at required margin with zero warning buffer
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** a position yielding `effective_collateral_cents == 25_000`
- **WHEN** `evaluate(positions, loan_cents=50_000)` is invoked (`req = 25_000`, `warn = 25_000`)
- **THEN** `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Exact boundary at required margin with positive warning buffer
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)`
- **AND** a position yielding `effective_collateral_cents == 25_000`
- **WHEN** `evaluate(positions, loan_cents=50_000)` is invoked (`req = 25_000`, `warn = 27_500`)
- **THEN** `shortfall_cents == 0`
- **AND** `status == MarginStatus.WARNING`

#### Scenario: Exact boundary at warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)`
- **AND** a position yielding `effective_collateral_cents == 27_500`
- **WHEN** `evaluate(positions, loan_cents=50_000)` is invoked (`req = 25_000`, `warn = 27_500`)
- **THEN** `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Per-position integer floor truncation
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)`
- **AND** two positions of `AssetClass.TREASURY` (`9_500` bps) each with `market_value_cents=1`
- **WHEN** `evaluate(positions, loan_cents=0)` is invoked
- **THEN** each position contributes `(1 * 9_500) // 10_000 == 0` so `effective_collateral_cents == 0` (not `1`)
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Zero loan with empty positions
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **WHEN** `evaluate(positions=(), loan_cents=0)` is invoked
- **THEN** `effective_collateral_cents == 0`
- **AND** `required_margin_cents == 0`
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Combined maintenance and warning buffer exceeding 10_000 bps
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=3_000)`
- **AND** a position `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_500)`
- **WHEN** `evaluate(positions, loan_cents=10_000)` is invoked (`req = 8_000`, `warn = 11_000`)
- **THEN** `effective_collateral_cents == 10_500`
- **AND** `required_margin_cents == 8_000`
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.WARNING`

#### Scenario: Invalid evaluator configuration parameters
- **GIVEN** invalid `maintenance_bps` values (`0`, `-1`, `10_001`) or invalid `warning_buffer_bps` values (`-1`, `10_001`)
- **WHEN** `MarginPolicyEvaluator(maintenance_bps=..., warning_buffer_bps=...)` is instantiated
- **THEN** a descriptive `ValueError` is raised

#### Scenario: Invalid loan or collateral inputs
- **GIVEN** a valid `MarginPolicyEvaluator(maintenance_bps=5_000)`
- **WHEN** `evaluate(positions=(), loan_cents=-1)` is called
- **THEN** a descriptive `ValueError` is raised
- **WHEN** `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-100)` is constructed
- **THEN** a Pydantic `ValidationError` is raised
- **WHEN** `CollateralPosition.model_validate({"symbol": "USD", "asset_class": "cash", "market_value_cents": 100, "unexpected": 1})` is called
- **THEN** a Pydantic `ValidationError` is raised
