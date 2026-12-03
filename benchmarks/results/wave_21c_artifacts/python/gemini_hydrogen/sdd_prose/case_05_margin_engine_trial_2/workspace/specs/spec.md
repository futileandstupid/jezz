# Feature Specification: Margin Policy Engine

## 1. Overview

The Margin Policy Engine computes collateralized margin health for a portfolio of `CollateralPosition` records against a loan amount in exact integer cents. It applies asset-class-specific collateral haircut weights (in basis points, `bps`) using floor integer division, compares effective collateral against required maintenance and warning thresholds, and returns an immutable `MarginSnapshot` indicating the account's `MarginStatus` and any shortfall.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Persona User Stories

1. **Portfolio Risk Analyst — Collateral Valuation**
   - **As a** Portfolio Risk Analyst,
   - **I want** each collateral position to be weighted by its asset class's basis-point haircut using exact integer cent arithmetic,
   - **so that** effective collateral values are deterministic and free of floating-point rounding drift.

2. **Margin Operations Officer — Threshold & Status Classification**
   - **As a** Margin Operations Officer,
   - **I want** accounts to be classified as `HEALTHY`, `WARNING`, or `LIQUIDATE` with an exact `shortfall_cents` figure,
   - **so that** I can trigger early-warning notifications before a liquidation breach occurs.

3. **Platform Engineer — Strict Input & Contract Validation**
   - **As a** Platform Engineer,
   - **I want** all data models and evaluator parameters to enforce strict type and range boundaries at construction and evaluation time,
   - **so that** invalid basis-point configurations or negative monetary amounts fail fast with descriptive errors.

---

## 3. Public Module, Type, and Function Signatures

### `src/margin_engine/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, Field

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

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling
- **REQ-1**: WHEN defining `AssetClass`, THE SYSTEM SHALL declare a `StrEnum` with members `CASH = "cash"` (10,000 bps), `TREASURY = "treasury"` (9,500 bps), `CORP_BOND = "corp_bond"` (8,000 bps), `EQUITY = "equity"` (7,000 bps), and `CRYPTO = "crypto"` (4,000 bps).
- **REQ-2**: WHEN defining `MarginStatus`, THE SYSTEM SHALL declare a `StrEnum` with members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-3**: WHEN constructing a `CollateralPosition`, THE SYSTEM SHALL require `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` where `market_value_cents >= 0`, rejecting negative values or unexpected fields.
- **REQ-4**: WHEN constructing a `MarginSnapshot`, THE SYSTEM SHALL store `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.

### 4.2 Policy Configuration & Input Validation
- **REQ-5**: WHEN instantiating `MarginPolicyEvaluator`, THE SYSTEM SHALL validate that `maintenance_bps` is an integer in `[1, 10_000]` and `warning_buffer_bps` (default `0`) is an integer in `[0, 10_000]`, raising `ValueError` otherwise.
- **REQ-6**: WHEN `evaluate` is called with `loan_cents < 0`, THE SYSTEM SHALL raise `ValueError`.

### 4.3 Exact Integer Margin Evaluation
- **REQ-7**: WHEN `evaluate` computes effective collateral, THE SYSTEM SHALL calculate each position's contribution as `(p.market_value_cents * bps) // 10_000` using a lookup table for `AssetClass` basis points and sum all contributions into `effective_collateral_cents` without using floating-point arithmetic.
- **REQ-8**: WHEN `evaluate` computes margin thresholds, THE SYSTEM SHALL calculate `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` and `warn_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`.
- **REQ-9**: WHEN `evaluate` computes the shortfall, THE SYSTEM SHALL set `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-10**: WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status` to `MarginStatus.LIQUIDATE`.
- **REQ-11**: WHEN `required_margin_cents <= effective_collateral_cents < warn_threshold_cents`, THE SYSTEM SHALL set `status` to `MarginStatus.WARNING`.
- **REQ-12**: WHEN `effective_collateral_cents >= warn_threshold_cents`, THE SYSTEM SHALL set `status` to `MarginStatus.HEALTHY`.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio above warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000))`
- **AND** `loan_cents = 200_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `170_000` (`100_000 + 70_000`), `required_margin_cents` equals `100_000`, `shortfall_cents` equals `0`, and `status` is `MarginStatus.HEALTHY` (since `170_000 >= 120_000`).

#### Scenario: Warning band when effective collateral is between required and warning thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a position `(CollateralPosition(symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=137_500),)` (effective `110_000` cents)
- **AND** `loan_cents = 200_000` (required `100_000`, warning `120_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `110_000`, `required_margin_cents` equals `100_000`, `shortfall_cents` equals `0`, and `status` is `MarginStatus.WARNING`.

#### Scenario: Liquidation triggered when effective collateral is below required margin
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a position `(CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000),)` (effective `40_000` cents)
- **AND** `loan_cents = 100_000` (required `80_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `40_000`, `required_margin_cents` equals `80_000`, `shortfall_cents` equals `40_000`, and `status` is `MarginStatus.LIQUIDATE`.

#### Scenario: Exact integer floor division and boundary equality
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** a position `(CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_005),)` (effective `(10_005 * 9_500) // 10_000 = 9_504` cents)
- **AND** `loan_cents = 19_008` (required `9_504`, warning `9_504`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` equals `9_504`, `required_margin_cents` equals `9_504`, `shortfall_cents` equals `0`, and `status` is `MarginStatus.HEALTHY` (because `warning_buffer_bps=0` makes `warn == req` and `eff >= warn`).

#### Scenario: Zero loan and empty positions
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** empty positions `()` and `loan_cents = 0`
- **WHEN** `evaluate((), 0)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Invalid configuration or input rejection
- **GIVEN** out-of-range parameters (`maintenance_bps=0`, `maintenance_bps=10_001`, `warning_buffer_bps=-1`, `warning_buffer_bps=10_001`), a negative `loan_cents=-1`, or a `CollateralPosition` with `market_value_cents=-1`
- **WHEN** constructing `MarginPolicyEvaluator`, `CollateralPosition`, or calling `evaluate`
- **THEN** THE SYSTEM SHALL raise a `ValueError` (including Pydantic `ValidationError` for model fields).
