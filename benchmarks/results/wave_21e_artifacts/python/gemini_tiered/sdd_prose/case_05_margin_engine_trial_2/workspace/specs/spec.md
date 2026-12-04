# Margin Engine Specification (`spec.md`)

## 1. Overview

The `margin_engine` package provides deterministic, exact-integer collateral valuation and maintenance margin evaluation for lending accounts. It defines strongly typed Pydantic v2 data contracts and enums in `src/margin_engine/contracts.py`, implements policy-driven margin evaluation in `src/margin_engine/evaluator.py`, and verifies all normal and edge-case behaviors via `pytest` in `tests/test_margin_engine.py`.

All monetary calculations target Python 3.14 and use exact integer arithmetic in cents and basis points (`bps`, where `10_000 bps = 100%`) without floating-point operations.

---

## 2. Target Files & Public API Signatures

### 2.1 `src/margin_engine/contracts.py`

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

**Collateral Weight Lookup Mapping (Basis Points):**

| `AssetClass` | String Value | Weight (`bps`) |
| --- | --- | --- |
| `AssetClass.CASH` | `"cash"` | `10_000` |
| `AssetClass.TREASURY` | `"treasury"` | `9_500` |
| `AssetClass.CORP_BOND` | `"corp_bond"` | `8_000` |
| `AssetClass.EQUITY` | `"equity"` | `7_000` |
| `AssetClass.CRYPTO` | `"crypto"` | `4_000` |

### 2.2 `src/margin_engine/evaluator.py`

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

### 2.3 `tests/test_margin_engine.py`

Comprehensive `pytest` test suite covering contracts, validation errors, haircut lookup weights, exact integer arithmetic, status thresholds (`HEALTHY`, `WARNING`, `LIQUIDATE`), zero-loan/empty-portfolio edge cases, and invalid parameter rejection.

---

## 3. User Stories

### US-1: Structured Collateral & Margin Data Contracts
**As a** risk platform engineer, **I want** strongly typed `StrEnum` and Pydantic `BaseModel` contracts for asset classes, collateral positions, and margin snapshots, **so that** portfolio inputs and evaluation outputs are strictly validated and reject malformed or unexpected fields.

### US-2: Asset-Class Haircut Valuation
**As a** credit risk analyst, **I want** each collateral position's market value in cents to be weighted by its asset-class basis-point factor using exact integer division, **so that** effective collateral is deterministic and free from floating-point rounding drift.

### US-3: Configurable Maintenance & Warning Policy Evaluation
**As a** margin operations manager, **I want** to configure a `MarginPolicyEvaluator` with a maintenance margin ratio (`maintenance_bps`) and an optional warning buffer (`warning_buffer_bps`), **so that** accounts are accurately classified as `HEALTHY`, `WARNING`, or `LIQUIDATE` with exact shortfall amounts.

### US-4: Defensive Input & Boundary Validation
**As a** backend developer, **I want** invalid policy ratios, negative loan amounts, negative market values, and unexpected JSON fields to raise descriptive validation or `ValueError` exceptions, **so that** silent miscalculations cannot occur in production.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling
- **REQ-001:** THE SYSTEM SHALL define `AssetClass(StrEnum)` in `src/margin_engine/contracts.py` with exact members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-002:** THE SYSTEM SHALL define `MarginStatus(StrEnum)` in `src/margin_engine/contracts.py` with exact members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-003:** THE SYSTEM SHALL define `CollateralPosition(BaseModel)` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `>= 0`.
- **REQ-004:** THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.
- **REQ-005:** WHEN unexpected or malformed fields are passed to `CollateralPosition` or `MarginSnapshot`, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError` (`extra="forbid"`).
- **REQ-006:** WHEN `market_value_cents < 0` is provided to `CollateralPosition`, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError`.

### 4.2 Policy Configuration
- **REQ-007:** THE SYSTEM SHALL define `MarginPolicyEvaluator` in `src/margin_engine/evaluator.py` accepting `maintenance_bps: int` and `warning_buffer_bps: int = 0`.
- **REQ-008:** WHEN `maintenance_bps` is not in the inclusive range `1..10_000` (or is a `bool`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-009:** WHEN `warning_buffer_bps` is not in the inclusive range `0..10_000` (or is a `bool`), THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Exact Integer Valuation & Margin Evaluation
- **REQ-010:** WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0` (or a `bool`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-011:** THE SYSTEM SHALL map each `AssetClass` to its collateral weight in basis points via a lookup table (`CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, `CRYPTO: 4_000`) rather than an `if/elif` chain.
- **REQ-012:** WHEN evaluating `positions: tuple[CollateralPosition, ...]`, THE SYSTEM SHALL compute `effective_collateral_cents` using exact integer arithmetic as `sum((p.market_value_cents * bps) // 10_000 for p in positions)`.
- **REQ-013:** WHEN evaluating `loan_cents`, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` using exact integer arithmetic.
- **REQ-014:** WHEN evaluating `loan_cents`, THE SYSTEM SHALL compute `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer arithmetic.
- **REQ-015:** THE SYSTEM SHALL compute `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-016:** WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-017:** WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-018:** WHEN `effective_collateral_cents >= warning_threshold_cents` (including when `warning_buffer_bps == 0` and `effective_collateral_cents >= required_margin_cents`), THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.
- **REQ-019:** THE SYSTEM SHALL perform all calculations without using `float` arithmetic.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio above warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000), CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000))`
- **WHEN** `evaluate(positions, loan_cents=200_000)` is called
- **THEN** `effective_collateral_cents` is `170_000` (`100_000 + 70_000`)
- **AND** `required_margin_cents` is `100_000` (`(200_000 * 5_000) // 10_000`)
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY` (since `170_000 >= 120_000`).

#### Scenario: Warning state between required margin and warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=275_000),)`
- **WHEN** `evaluate(positions, loan_cents=200_000)` is called
- **THEN** `effective_collateral_cents` is `110_000` (`(275_000 * 4_000) // 10_000`)
- **AND** `required_margin_cents` is `100_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.WARNING` (since `100_000 <= 110_000 < 120_000`).

#### Scenario: Liquidation state with positive shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** positions `(CollateralPosition(symbol="CORP1", asset_class=AssetClass.CORP_BOND, market_value_cents=50_000),)`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called
- **THEN** `effective_collateral_cents` is `40_000` (`(50_000 * 8_000) // 10_000`)
- **AND** `required_margin_cents` is `80_000`
- **AND** `shortfall_cents` is `40_000`
- **AND** `status` is `MarginStatus.LIQUIDATE`.

#### Scenario: Exact boundary equality transitions
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)` and `loan_cents=100_000` (`req=50_000`, `warn=60_000`)
- **WHEN** `effective_collateral_cents == 50_000`
- **THEN** `status` is `MarginStatus.WARNING` and `shortfall_cents == 0`
- **WHEN** `effective_collateral_cents == 60_000`
- **THEN** `status` is `MarginStatus.HEALTHY` and `shortfall_cents == 0`
- **WHEN** `effective_collateral_cents == 49_999`
- **THEN** `status` is `MarginStatus.LIQUIDATE` and `shortfall_cents == 1`.

#### Scenario: Zero warning buffer defaults to no warning band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)` (`warning_buffer_bps=0`)
- **AND** positions yielding `effective_collateral_cents == 50_000`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called
- **THEN** `required_margin_cents` is `50_000`, `shortfall_cents` is `0`, and `status` is `MarginStatus.HEALTHY`.

#### Scenario: Per-position integer floor truncation conservation
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=10_000)`
- **AND** two `TREASURY` positions each with `market_value_cents=1` (`(1 * 9_500) // 10_000 == 0` per position)
- **WHEN** `evaluate(positions, loan_cents=0)` is called
- **THEN** `effective_collateral_cents` is `0`, `required_margin_cents` is `0`, `shortfall_cents` is `0`, and `status` is `MarginStatus.HEALTHY`.

#### Scenario: Empty portfolio with zero loan vs non-zero loan
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)` and `positions=()`
- **WHEN** `evaluate((), loan_cents=0)` is called
- **THEN** `MarginSnapshot(effective_collateral_cents=0, required_margin_cents=0, shortfall_cents=0, status=MarginStatus.HEALTHY)` is returned
- **WHEN** `evaluate((), loan_cents=10_000)` is called
- **THEN** `MarginSnapshot(effective_collateral_cents=0, required_margin_cents=5_000, shortfall_cents=5_000, status=MarginStatus.LIQUIDATE)` is returned.

#### Scenario: Invalid configuration and inputs are rejected
- **GIVEN** out-of-range `maintenance_bps` (`0`, `-1`, `10_001`) or out-of-range `warning_buffer_bps` (`-1`, `10_001`)
- **WHEN** `MarginPolicyEvaluator` is instantiated
- **THEN** a `ValueError` is raised
- **GIVEN** a valid `MarginPolicyEvaluator` and `loan_cents=-1`
- **WHEN** `evaluate((), loan_cents=-1)` is called
- **THEN** a `ValueError` is raised
- **GIVEN** `CollateralPosition` with `market_value_cents=-1` or an unexpected extra field
- **WHEN** the model is instantiated
- **THEN** a Pydantic `ValidationError` is raised.
