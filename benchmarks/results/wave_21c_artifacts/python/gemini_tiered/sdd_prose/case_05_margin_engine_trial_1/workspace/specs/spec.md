# Specification: Margin Policy Evaluation Engine

## 1. Overview

This specification defines the `margin_engine` package for deterministic, exact-integer collateral valuation and margin status evaluation in Python 3.14. All monetary calculations use integer cents and basis-point (`bps`, 1/10,000) floor division to guarantee zero floating-point drift.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Public Module, Type, and Function Signatures

### `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field

class AssetClass(StrEnum):
    CASH = "cash"          # 10_000 bps (100%)
    TREASURY = "treasury"  # 9_500 bps  (95%)
    CORP_BOND = "corp_bond"  # 8_000 bps (80%)
    EQUITY = "equity"      # 7_000 bps  (70%)
    CRYPTO = "crypto"      # 4_000 bps  (40%)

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
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)

COLLATERAL_WEIGHT_BPS: dict[AssetClass, int] = {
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

## 3. Persona User Stories

### US-1: Collateral Portfolio Valuation
As a Risk Officer, I want collateral positions across cash, treasuries, corporate bonds, equities, and crypto to be weighted using exact integer basis-point arithmetic, so that effective collateral value is deterministic and free from floating-point rounding discrepancies.

### US-2: Margin Health and Threshold Classification
As a Margin Operations Engineer, I want to configure maintenance margin and warning buffer thresholds in basis points and evaluate an account's positions against its loan balance, so that accounts are accurately classified as `healthy`, `warning`, or `liquidate` with an exact shortfall figure.

### US-3: Strict Contract Validation and Fault Containment
As a Platform Integrator, I want malformed positions, unexpected JSON fields, out-of-range basis-point parameters, and negative loan values to be rejected immediately with descriptive validation errors, so that invalid risk inputs never silently propagate through downstream liquidation pipelines.

---

## 4. EARS Functional & Non-Functional Requirements

### Data Contracts (`src/margin_engine/contracts.py`)
- **REQ-01**: WHEN `AssetClass` is referenced, THE SYSTEM SHALL expose a `StrEnum` with members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-02**: WHEN `MarginStatus` is referenced, THE SYSTEM SHALL expose a `StrEnum` with members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-03**: WHEN a `CollateralPosition` is instantiated or parsed from JSON, THE SYSTEM SHALL validate `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` where `market_value_cents >= 0`, and SHALL reject negative values or unexpected extra fields.
- **REQ-04**: WHEN a `MarginSnapshot` is instantiated or serialized, THE SYSTEM SHALL enforce fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`, and SHALL reject unexpected extra fields.

### Policy Configuration (`src/margin_engine/evaluator.py`)
- **REQ-05**: WHEN `MarginPolicyEvaluator(maintenance_bps, warning_buffer_bps=0)` is initialized with `maintenance_bps` outside the closed integer range `1..10_000`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-06**: WHEN `MarginPolicyEvaluator(maintenance_bps, warning_buffer_bps=0)` is initialized with `warning_buffer_bps` outside the closed integer range `0..10_000`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-07**: WHEN looking up the collateral weight in basis points for an `AssetClass`, THE SYSTEM SHALL use a lookup table mapping `CASH -> 10_000`, `TREASURY -> 9_500`, `CORP_BOND -> 8_000`, `EQUITY -> 7_000`, and `CRYPTO -> 4_000` rather than a chain of `if/elif` statements.

### Margin Evaluation Arithmetic (`MarginPolicyEvaluator.evaluate`)
- **REQ-08**: WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09**: WHEN `evaluate(positions, loan_cents)` computes effective collateral, THE SYSTEM SHALL calculate `effective_collateral_cents = sum((p.market_value_cents * bps) // 10_000 for p in positions)` using exact integer arithmetic without floating-point operations.
- **REQ-10**: WHEN `evaluate(positions, loan_cents)` computes margin thresholds, THE SYSTEM SHALL calculate `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` and `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer arithmetic.
- **REQ-11**: WHEN `evaluate(positions, loan_cents)` computes margin shortfall, THE SYSTEM SHALL calculate `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-12**: WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-13**: WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-14**: WHEN `effective_collateral_cents >= warning_threshold_cents` (including when `warning_buffer_bps == 0` and `effective_collateral_cents >= required_margin_cents`), THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.

### Quality & Verification
- **REQ-15**: WHEN unit tests in `tests/test_margin_engine.py` are executed via `pytest`, THE SYSTEM SHALL verify all asset-class weights, exact integer floor-division behavior, boundary conditions for `HEALTHY`/`WARNING`/`LIQUIDATE`, zero-loan and empty-portfolio cases, and error handling for invalid parameters and unexpected model fields.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy Multi-Asset Portfolio Above Warning Threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `((symbol="USD", asset_class=CASH, market_value_cents=100_000), (symbol="AAPL", asset_class=EQUITY, market_value_cents=100_000))` and `loan_cents=200_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `170_000` (`100_000 + 70_000`)
- **AND** `required_margin_cents` equals `100_000` (`(200_000 * 5_000) // 10_000`)
- **AND** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.HEALTHY` (since `170_000 >= 120_000`).

#### Scenario: Account in Warning Zone Between Required and Warning Thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a single position `(symbol="BTC", asset_class=CRYPTO, market_value_cents=275_000)` and `loan_cents=200_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `110_000` (`(275_000 * 4_000) // 10_000`)
- **AND** `required_margin_cents` equals `100_000` and warning threshold equals `120_000`
- **AND** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.WARNING` (since `100_000 <= 110_000 < 120_000`).

#### Scenario: Account Below Required Margin Triggers Liquidation with Shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a single position `(symbol="UST", asset_class=TREASURY, market_value_cents=100_000)` and `loan_cents=150_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `95_000` (`(100_000 * 9_500) // 10_000`)
- **AND** `required_margin_cents` equals `120_000` (`(150_000 * 8_000) // 10_000`)
- **AND** `shortfall_cents` equals `25_000` (`120_000 - 95_000`)
- **AND** `status` equals `MarginStatus.LIQUIDATE`.

#### Scenario: Exact Integer Floor Division Without Floating-Point Drift
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=0)`
- **AND** a single position `(symbol="BOND", asset_class=CORP_BOND, market_value_cents=10_001)` and `loan_cents=10_001`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `(10_001 * 8_000) // 10_000 = 8_000`
- **AND** `required_margin_cents` equals `(10_001 * 3_333) // 10_000 = 3_333`
- **AND** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.HEALTHY`.

#### Scenario: Zero Loan Balance and Empty Positions
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** `positions = ()` and `loan_cents = 0`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Boundary Equality at Required and Warning Thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)` and `loan_cents = 100_000` (`req = 50_000`, `warn = 60_000`)
- **WHEN** `effective_collateral_cents == 50_000`
- **THEN** `status == MarginStatus.WARNING` and `shortfall_cents == 0`
- **WHEN** `effective_collateral_cents == 60_000`
- **THEN** `status == MarginStatus.HEALTHY` and `shortfall_cents == 0`.

#### Scenario: Invalid Configuration, Negative Loan, and Unexpected JSON Fields Rejected
- **GIVEN** `maintenance_bps = 0` or `maintenance_bps = 10_001` or `warning_buffer_bps = -1` or `warning_buffer_bps = 10_001`
- **WHEN** `MarginPolicyEvaluator(...)` is initialized
- **THEN** the system raises `ValueError`.
- **GIVEN** a valid `MarginPolicyEvaluator` and `loan_cents = -1`
- **WHEN** `evaluate((), -1)` is called
- **THEN** the system raises `ValueError`.
- **GIVEN** JSON payload `{"symbol": "USD", "asset_class": "cash", "market_value_cents": 100, "extra_field": 1}`
- **WHEN** `CollateralPosition.model_validate_json(...)` is called
- **THEN** Pydantic raises `ValidationError`.
