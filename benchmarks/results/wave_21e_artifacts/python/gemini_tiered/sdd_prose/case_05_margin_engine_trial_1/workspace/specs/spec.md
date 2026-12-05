# Specification: Margin Policy Engine (`margin_engine`)

## 1. Overview

This specification defines the `margin_engine` package for evaluating collateralized loan margin health using exact integer-cent arithmetic and deterministic haircut weights across asset classes. All monetary calculations MUST use integer arithmetic (basis points scaled by `10_000`) with zero floating-point operations.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Persona User Stories

### US-1: Collateral Contract Modeling
**As a** risk platform engineer,
**I want** strongly typed data contracts for asset classes, margin statuses, collateral positions, and margin snapshots,
**so that** upstream portfolio services and downstream liquidation workflows exchange validated, unambiguous payloads.

### US-2: Deterministic Margin Evaluation
**As a** margin risk officer,
**I want** to evaluate a portfolio of collateral positions against a loan balance using asset-class haircut weights and configurable maintenance/warning thresholds in basis points,
**so that** accounts are accurately classified as `healthy`, `warning`, or `liquidate` with exact integer-cent shortfall figures.

### US-3: Input Validation & Policy Guardrails
**As a** compliance engineer,
**I want** invalid policy thresholds, negative monetary values, and unexpected payload fields to be rejected immediately with descriptive `ValueError` or Pydantic `ValidationError` exceptions,
**so that** misconfigured risk parameters or corrupted payloads can never silently produce incorrect margin decisions.

---

## 3. Public Module, Type, and Function Signatures

Target Python version: **Python 3.14**.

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

#### Asset Class Collateral Weights (Basis Points)
A lookup table (mapping `AssetClass` to `int` basis points, avoiding `if/elif` chains) SHALL define the effective collateral weight for each `AssetClass`:

| `AssetClass` | String Value | Weight (`bps`) |
| :--- | :--- | ---: |
| `AssetClass.CASH` | `"cash"` | `10_000` |
| `AssetClass.TREASURY` | `"treasury"` | `9_500` |
| `AssetClass.CORP_BOND` | `"corp_bond"` | `8_000` |
| `AssetClass.EQUITY` | `"equity"` | `7_000` |
| `AssetClass.CRYPTO` | `"crypto"` | `4_000` |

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

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling
- **REQ-01**: THE SYSTEM SHALL define `AssetClass(StrEnum)` in `src/margin_engine/contracts.py` with members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-02**: THE SYSTEM SHALL define `MarginStatus(StrEnum)` in `src/margin_engine/contracts.py` with members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-03**: THE SYSTEM SHALL define `CollateralPosition(BaseModel)` in `src/margin_engine/contracts.py` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `>= 0`.
- **REQ-04**: THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` in `src/margin_engine/contracts.py` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.
- **REQ-05**: WHEN an unexpected extra field is supplied to `CollateralPosition` or `MarginSnapshot`, THE SYSTEM SHALL reject the input by raising a Pydantic validation error (`extra="forbid"`).
- **REQ-06**: WHEN `market_value_cents` is negative (`< 0`) on `CollateralPosition`, THE SYSTEM SHALL reject the input by raising a Pydantic validation error.

### 4.2 Policy Initialization & Guardrails
- **REQ-07**: WHEN `MarginPolicyEvaluator` is instantiated with `maintenance_bps` outside the inclusive range `1..10_000` (or as a non-integer / boolean), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08**: WHEN `MarginPolicyEvaluator` is instantiated with `warning_buffer_bps` outside the inclusive range `0..10_000` (or as a non-integer / boolean), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09**: WHEN `warning_buffer_bps` is omitted during `MarginPolicyEvaluator` instantiation, THE SYSTEM SHALL default `warning_buffer_bps` to `0`.

### 4.3 Margin Evaluation & Exact Integer Arithmetic
- **REQ-10**: WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0` (or a non-integer / boolean), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11**: THE SYSTEM SHALL resolve each position's collateral weight `bps` via a dictionary lookup table keyed by `AssetClass` (`CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, `CRYPTO: 4_000`).
- **REQ-12**: WHEN `evaluate(positions, loan_cents)` computes effective collateral, THE SYSTEM SHALL compute `effective_collateral_cents = sum((p.market_value_cents * bps) // 10_000 for p in positions)` using exact integer floor division without any `float` arithmetic.
- **REQ-13**: WHEN `evaluate(positions, loan_cents)` computes margin thresholds, THE SYSTEM SHALL compute:
  - `required_margin_cents = (loan_cents * maintenance_bps) // 10_000`
  - `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`
  - `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`
- **REQ-14**: WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-15**: WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-16**: WHEN `effective_collateral_cents >= warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.
- **REQ-17**: WHEN `positions` is an empty tuple `()`, THE SYSTEM SHALL compute `effective_collateral_cents = 0` and classify the snapshot according to REQ-13 through REQ-16.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio across mixed asset classes
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(
    CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=20_000),
    CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=10_000),
    CollateralPosition(symbol="IGB", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),
    CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=10_000),
    CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=10_000),
  )`
- **WHEN** `evaluate(positions, loan_cents=80_000)` is called
- **THEN** `effective_collateral_cents` is `20_000 + 9_500 + 8_000 + 7_000 + 4_000 = 48_500`
- **AND** `required_margin_cents` is `(80_000 * 5_000) // 10_000 = 40_000`
- **AND** warning threshold is `(80_000 * 6_000) // 10_000 = 48_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`.

#### Scenario: Warning band when effective collateral meets required margin but is below warning threshold
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** a single position `(CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=60_000),)` (effective collateral `42_000`)
- **WHEN** `evaluate(positions, loan_cents=80_000)` is called (`required_margin_cents=40_000`, warning threshold `48_000`)
- **THEN** `effective_collateral_cents` is `42_000`
- **AND** `required_margin_cents` is `40_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.WARNING`.

#### Scenario: Boundary equality at required margin triggers WARNING when warning buffer is positive
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)`
- **AND** a single position `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),)`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req=50_000`, `warn=55_000`)
- **THEN** `effective_collateral_cents` is `50_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.WARNING`.

#### Scenario: Boundary equality at warning threshold is HEALTHY
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)`
- **AND** a single position `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=55_000),)`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req=50_000`, `warn=55_000`)
- **THEN** `effective_collateral_cents` is `55_000`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`.

#### Scenario: Default zero warning buffer skips WARNING state
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)` (default `warning_buffer_bps=0`)
- **AND** a single position `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000),)`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req=50_000`, `warn=50_000`)
- **THEN** `status` is `MarginStatus.HEALTHY` and `shortfall_cents` is `0`.

#### Scenario: Liquidation when effective collateral falls below required margin
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=7_500, warning_buffer_bps=1_000)`
- **AND** a single position `(CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000),)` (effective collateral `40_000`)
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req=75_000`)
- **THEN** `effective_collateral_cents` is `40_000`
- **AND** `required_margin_cents` is `75_000`
- **AND** `shortfall_cents` is `35_000`
- **AND** `status` is `MarginStatus.LIQUIDATE`.

#### Scenario: Exact integer floor division truncation per position
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=0)`
- **AND** two positions `(
    CollateralPosition(symbol="UST1", asset_class=AssetClass.TREASURY, market_value_cents=101),
    CollateralPosition(symbol="UST2", asset_class=AssetClass.TREASURY, market_value_cents=101),
  )`
- **WHEN** `evaluate(positions, loan_cents=101)` is called
- **THEN** each position contributes `(101 * 9_500) // 10_000 = 95`, so `effective_collateral_cents` is `190` (not `191` from summing before dividing)
- **AND** `required_margin_cents` is `(101 * 3_333) // 10_000 = 33`
- **AND** `shortfall_cents` is `0`
- **AND** `status` is `MarginStatus.HEALTHY`.

#### Scenario: Zero loan and empty positions
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **WHEN** `evaluate((), loan_cents=0)` is called
- **THEN** `effective_collateral_cents` is `0`, `required_margin_cents` is `0`, `shortfall_cents` is `0`, and `status` is `MarginStatus.HEALTHY`.

#### Scenario: Invalid policy parameters and inputs are rejected
- **GIVEN** invalid parameters
- **WHEN** instantiating `MarginPolicyEvaluator(maintenance_bps=0)`, `MarginPolicyEvaluator(maintenance_bps=10_001)`, `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)`, or `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=10_001)`
- **THEN** a `ValueError` is raised in every case.
- **WHEN** calling `evaluate((), loan_cents=-1)`
- **THEN** a `ValueError` is raised.
- **WHEN** constructing `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)` or passing an unexpected field `extra_field="x"`
- **THEN** a Pydantic `ValidationError` is raised.
