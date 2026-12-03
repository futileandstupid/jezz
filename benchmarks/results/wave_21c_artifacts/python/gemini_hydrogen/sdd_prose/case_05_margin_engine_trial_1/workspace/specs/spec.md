# Specification: Margin Policy Engine (`margin_engine`)

## 1. Overview & Target Files

This specification defines a deterministic, integer-arithmetic collateral margin evaluation engine targeting Python 3.14 and Pydantic v2.

Target files:
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Public Module, Type, and Function Signatures

### `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, Field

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
    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)

class MarginSnapshot(BaseModel):
    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

Asset class advance rates (basis points out of `10_000`, stored as a lookup mapping):
- `AssetClass.CASH`: `10_000` bps
- `AssetClass.TREASURY`: `9_500` bps
- `AssetClass.CORP_BOND`: `8_000` bps
- `AssetClass.EQUITY`: `7_000` bps
- `AssetClass.CRYPTO`: `4_000` bps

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

---

## 3. Persona User Stories

- **US-1 (Risk Officer):** As a Risk Officer, I want collateral positions to be weighted by asset-class advance rates in basis points using exact integer arithmetic, so that effective collateral value is deterministic and free of floating-point rounding drift.
- **US-2 (Margin Operations Analyst):** As a Margin Operations Analyst, I want the evaluator to classify an account into `healthy`, `warning`, or `liquidate` and compute exact `shortfall_cents`, so that automated margin calls and liquidation workflows trigger at precise thresholds.
- **US-3 (Platform Engineer):** As a Platform Engineer, I want strict input validation on policy basis points, market values, and loan amounts, so that invalid configurations or negative monetary amounts fail fast with descriptive errors.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling
- **REQ-1:** WHEN `CollateralPosition` is instantiated, THE SYSTEM SHALL require `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int >= 0`.
- **REQ-2:** WHEN `CollateralPosition` receives `market_value_cents < 0` or an invalid `asset_class`, THE SYSTEM SHALL raise a Pydantic `ValidationError` (subclass of `ValueError`).
- **REQ-3:** WHEN `MarginSnapshot` is instantiated, THE SYSTEM SHALL expose `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.

### 4.2 Policy Configuration
- **REQ-4:** WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside `1..10_000` (inclusive), THE SYSTEM SHALL raise `ValueError`.
- **REQ-5:** WHEN `MarginPolicyEvaluator` is initialized with `warning_buffer_bps` outside `0..10_000` (inclusive), THE SYSTEM SHALL raise `ValueError`.
- **REQ-6:** WHEN `MarginPolicyEvaluator` maps an `AssetClass` to its advance rate in basis points, THE SYSTEM SHALL use a lookup table (`dict[AssetClass, int]`) rather than `if/elif` branching.

### 4.3 Evaluation & Exact Integer Arithmetic
- **REQ-7:** WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-8:** WHEN `evaluate(positions, loan_cents)` is called with valid inputs, THE SYSTEM SHALL compute `effective_collateral_cents` as `sum((p.market_value_cents * bps) // 10_000 for p in positions)` using exact integer floor division.
- **REQ-9:** WHEN `evaluate(positions, loan_cents)` is called with valid inputs, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` and `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer floor division.
- **REQ-10:** WHEN `evaluate(positions, loan_cents)` computes `shortfall_cents`, THE SYSTEM SHALL set `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-11:** WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-12:** WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-13:** WHEN `effective_collateral_cents >= warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy account with diversified collateral
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000))`
- **AND** `loan_cents = 100_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `50_000 + 70_000 = 120_000`
- **AND** `required_margin_cents` is `80_000` and `warning_threshold_cents` is `90_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`

#### Scenario: Warning state between required margin and warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** a single `TREASURY` position with `market_value_cents = 90_000` (effective `85_500`)
- **AND** `loan_cents = 100_000` (`required_margin_cents = 80_000`, `warning_threshold_cents = 90_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `85_500`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.WARNING`

#### Scenario: Liquidation state with positive shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a single `CRYPTO` position with `market_value_cents = 150_000` (effective `60_000`)
- **AND** `loan_cents = 100_000` (`required_margin_cents = 80_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `60_000`
- **AND** `shortfall_cents` is `20_000`
- **AND** `status` is `MarginStatus.LIQUIDATE`

#### Scenario: Exact boundary equality and zero buffer
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=0)`
- **AND** a `CORP_BOND` position with `market_value_cents = 100_000` (effective `80_000`)
- **AND** `loan_cents = 100_000` (`required_margin_cents = 80_000`, `warning_threshold_cents = 80_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`

#### Scenario: Integer floor truncation per position
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)`
- **AND** two `TREASURY` positions each with `market_value_cents = 1` (`(1 * 9_500) // 10_000 = 0` each)
- **AND** `loan_cents = 0`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `0` (not `1`), conserving per-position integer floor arithmetic
- **AND** `status` is `MarginStatus.HEALTHY`

#### Scenario: Invalid policy parameters and negative inputs
- **GIVEN** `maintenance_bps = 0` or `maintenance_bps = 10_001` or `warning_buffer_bps = -1` or `warning_buffer_bps = 10_001`
- **WHEN** `MarginPolicyEvaluator` is initialized
- **THEN** `ValueError` is raised
- **GIVEN** a valid `MarginPolicyEvaluator` and `loan_cents = -1`
- **WHEN** `evaluate((), loan_cents)` is called
- **THEN** `ValueError` is raised
