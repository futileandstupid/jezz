# Margin Engine Specification (`spec.md`)

## 1. Overview

The `margin_engine` package provides deterministic, exact-integer collateral valuation and margin policy evaluation for multi-asset loan portfolios. All monetary quantities are represented in integer cents and all haircut/margin ratios are expressed in integer basis points (`bps`, where `10_000 bps = 100%`) using floor division (`// 10_000`) so no floating-point rounding drift occurs.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Persona User Stories

1. **Risk Analyst — Collateral Haircut Modeling**
   - **As a** Risk Analyst,
   - **I want** each collateral position to be classified by `AssetClass` with a deterministic basis-point valuation weight,
   - **so that** effective collateral is computed conservatively using exact integer arithmetic.

2. **Margin Operations Engine — Policy Evaluation**
   - **As a** Margin Operations Engine,
   - **I want** to evaluate a tuple of `CollateralPosition` records against a `loan_cents` balance using configurable `maintenance_bps` and `warning_buffer_bps`,
   - **so that** I receive a `MarginSnapshot` indicating `HEALTHY`, `WARNING`, or `LIQUIDATE` status and the exact `shortfall_cents`.

3. **Platform Engineer — Strict Contract & Input Validation**
   - **As a** Platform Engineer,
   - **I want** invalid policy bounds, negative monetary amounts, and unexpected model fields to fail fast with descriptive `ValueError` or `pydantic.ValidationError` exceptions,
   - **so that** corrupt or out-of-range inputs never silently produce invalid margin decisions.

---

## 3. Public Module, Type, and Function Signatures

### 3.1 `src/margin_engine/contracts.py`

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

1. **REQ-001 (AssetClass Haircut Weights)**: THE SYSTEM SHALL map each `AssetClass` member to its exact integer basis-point collateral weight via a lookup table: `CASH` -> `10_000`, `TREASURY` -> `9_500`, `CORP_BOND` -> `8_000`, `EQUITY` -> `7_000`, `CRYPTO` -> `4_000`.
2. **REQ-002 (Collateral Position Validation)**: WHEN a `CollateralPosition` is instantiated with `market_value_cents < 0` or unexpected extra fields, THE SYSTEM SHALL reject the input with a validation error.
3. **REQ-003 (Policy Parameter Validation)**: WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside `1..10_000` inclusive or `warning_buffer_bps` outside `0..10_000` inclusive, THE SYSTEM SHALL raise a descriptive `ValueError`.
4. **REQ-004 (Loan Amount Validation)**: WHEN `evaluate` is called with `loan_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
5. **REQ-005 (Exact Effective Collateral Calculation)**: WHEN `evaluate` computes effective collateral for `positions`, THE SYSTEM SHALL sum `(p.market_value_cents * bps) // 10_000` across all positions using exact integer arithmetic without `float`.
6. **REQ-006 (Exact Margin Thresholds & Shortfall)**: WHEN `evaluate` computes required margin, warning threshold, and shortfall, THE SYSTEM SHALL calculate `req = (loan_cents * maintenance_bps) // 10_000`, `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`, and `shortfall_cents = max(0, req - eff)`.
7. **REQ-007 (Margin Status Classification)**: WHEN `eff < req`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`; WHEN `req <= eff < warn`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`; OTHERWISE, THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio with multiple asset classes
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000))`
- **AND** `loan_cents = 100_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `50_000 + 70_000 = 120_000`
- **AND** `required_margin_cents` is `80_000` and `warn` threshold is `90_000`
- **AND** `shortfall_cents` is `0` and `status` is `MarginStatus.HEALTHY`.

#### Scenario: Warning band triggers when effective collateral is between required and warning thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** a position `(CollateralPosition(symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=105_000),)`
- **AND** `loan_cents = 100_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `84_000`
- **AND** `required_margin_cents` is `80_000` and `warn` threshold is `90_000`
- **AND** `shortfall_cents` is `0` and `status` is `MarginStatus.WARNING`.

#### Scenario: Liquidation triggered when effective collateral is below required margin
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** a position `(CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000),)`
- **AND** `loan_cents = 100_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents` is `40_000`
- **AND** `required_margin_cents` is `80_000`
- **AND** `shortfall_cents` is `40_000` and `status` is `MarginStatus.LIQUIDATE`.

#### Scenario: Boundary equality with zero warning buffer and empty positions
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)` (default `warning_buffer_bps=0`)
- **AND** empty positions `()` and `loan_cents = 0`
- **WHEN** `evaluate((), 0)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Invalid inputs raise descriptive errors
- **GIVEN** `maintenance_bps = 0` or `maintenance_bps = 10_001` or `warning_buffer_bps = -1` or `warning_buffer_bps = 10_001`
- **WHEN** `MarginPolicyEvaluator` is constructed
- **THEN** a `ValueError` is raised
- **AND WHEN** `evaluate` is called with `loan_cents = -1`
- **THEN** a `ValueError` is raised
- **AND WHEN** `CollateralPosition` is constructed with `market_value_cents = -1` or an unexpected field
- **THEN** a `ValidationError` is raised.
