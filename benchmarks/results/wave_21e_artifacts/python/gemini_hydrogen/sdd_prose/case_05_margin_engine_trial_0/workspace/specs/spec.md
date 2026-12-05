# Margin Engine Specification (`spec.md`)

## 1. Overview

The `margin_engine` package provides deterministic, integer-exact collateral valuation and margin status evaluation for prime-brokerage and lending accounts. All monetary quantities are represented in integer cents (`int`), and all haircut/margin ratios are expressed in integer basis points (`bps`, where `10_000 bps == 100%`) to prevent floating-point rounding drift.

### Target Files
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
    CASH = "cash"          # 10_000 bps
    TREASURY = "treasury"  # 9_500 bps
    CORP_BOND = "corp_bond"# 8_000 bps
    EQUITY = "equity"      # 7_000 bps
    CRYPTO = "crypto"      # 4_000 bps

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

---

## 3. Persona User Stories

- **US-1 (Risk Analyst):** As a Risk Analyst, I want each collateral asset class mapped to an exact integer basis-point collateralization weight, so that collateral haircuts are deterministic and free of floating-point rounding errors.
- **US-2 (Portfolio Risk Engine):** As a Portfolio Risk Engine, I want to validate collateral positions and margin policy parameters on construction, so that negative market values, negative loans, or out-of-range basis-point policies fail fast with descriptive errors.
- **US-3 (Margin Operations Officer):** As a Margin Operations Officer, I want an account's effective collateral, required margin, shortfall, and `HEALTHY` / `WARNING` / `LIQUIDATE` status computed in a single `MarginSnapshot`, so that automated margin calls and liquidation triggers act on unambiguous, auditable thresholds.

---

## 4. EARS Requirements

### Contracts & Data Modeling (`contracts.py`)
- **REQ-1:** THE SYSTEM SHALL define `AssetClass(StrEnum)` with members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-2:** THE SYSTEM SHALL associate each `AssetClass` with its exact collateral weight in basis points: `CASH` = `10_000`, `TREASURY` = `9_500`, `CORP_BOND` = `8_000`, `EQUITY` = `7_000`, and `CRYPTO` = `4_000`.
- **REQ-3:** THE SYSTEM SHALL define `MarginStatus(StrEnum)` with members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-4:** WHEN a `CollateralPosition(BaseModel)` is instantiated with `market_value_cents < 0`, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError`.
- **REQ-5:** WHEN a `CollateralPosition` or `MarginSnapshot` is instantiated with unexpected/extra fields or malformed types, THE SYSTEM SHALL reject the input via strict Pydantic model validation (`extra="forbid"`).

### Policy Configuration & Evaluation (`evaluator.py`)
- **REQ-6:** WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside `1..10_000` or `warning_buffer_bps` outside `0..10_000`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-7:** WHEN `MarginPolicyEvaluator.evaluate(positions, loan_cents)` is called with `loan_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-8:** WHEN `MarginPolicyEvaluator.evaluate` computes effective collateral, required margin, and warning threshold, THE SYSTEM SHALL use exact integer floor division (`// 10_000`) without any `float` arithmetic:
  - `effective_collateral_cents = sum((p.market_value_cents * bps) // 10_000 for p in positions)`
  - `required_margin_cents = (loan_cents * maintenance_bps) // 10_000`
  - `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`
  - `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`
- **REQ-9:** WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL return `status = MarginStatus.LIQUIDATE`.
- **REQ-10:** WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL return `status = MarginStatus.WARNING` and `shortfall_cents = 0`.
- **REQ-11:** WHEN `effective_collateral_cents >= warning_threshold_cents`, THE SYSTEM SHALL return `status = MarginStatus.HEALTHY` and `shortfall_cents = 0`.

---

## 5. Acceptance Scenarios

#### Scenario: Multi-asset portfolio evaluates as HEALTHY
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000))`
- **AND** `loan_cents = 180_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 50_000 + 70_000 == 120_000`
- **AND** `required_margin_cents == 90_000` and `warning_threshold_cents == 108_000`
- **AND** `shortfall_cents == 0` and `status == MarginStatus.HEALTHY`

#### Scenario: Portfolio falls into WARNING band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a single position `CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=100_000)` (`eff = 95_000`)
- **AND** `loan_cents = 180_000` (`req = 90_000`, `warn = 108_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `shortfall_cents == 0`
- **AND** `status == MarginStatus.WARNING`

#### Scenario: Portfolio breaches required margin and triggers LIQUIDATE
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a single position `CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000)` (`eff = 40_000`)
- **AND** `loan_cents = 100_000` (`req = 80_000`, `warn = 85_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 40_000`
- **AND** `required_margin_cents == 80_000`
- **AND** `shortfall_cents == 40_000`
- **AND** `status == MarginStatus.LIQUIDATE`

#### Scenario: Zero loan and empty positions
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** `positions = ()` and `loan_cents = 0`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Integer truncation boundary check (no float drift)
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=0)`
- **AND** `positions = (CollateralPosition(symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=10_001),)` (`eff = (10_001 * 8_000) // 10_000 == 8_000`)
- **AND** `loan_cents = 24_003` (`req = (24_003 * 3_333) // 10_000 == 8_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 8_000`, `required_margin_cents == 8_000`, `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Invalid policy or negative inputs raise descriptive errors
- **GIVEN** `maintenance_bps = 0` or `maintenance_bps = 10_001` or `warning_buffer_bps = -1` or `warning_buffer_bps = 10_001`
- **WHEN** `MarginPolicyEvaluator(...)` is constructed
- **THEN** a `ValueError` is raised
- **GIVEN** a valid `MarginPolicyEvaluator` and `loan_cents = -1`
- **WHEN** `evaluate((), -1)` is called
- **THEN** a `ValueError` is raised
- **GIVEN** `CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=-1)`
- **WHEN** constructed
- **THEN** a Pydantic `ValidationError` is raised
