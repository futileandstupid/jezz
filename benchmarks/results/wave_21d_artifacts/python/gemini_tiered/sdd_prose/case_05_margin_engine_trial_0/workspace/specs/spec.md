# Specification: Margin Policy Evaluator (`margin_engine`)

## 1. Overview

The `margin_engine` package provides deterministic, exact-integer collateral valuation and margin status evaluation for lending and brokerage portfolios. It computes effective collateral value after asset-class haircut weights (in basis points), derives maintenance and warning margin thresholds against an outstanding loan balance, calculates any margin shortfall in integer cents, and classifies portfolio health into `HEALTHY`, `WARNING`, or `LIQUIDATE`.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

### Constitutional Alignment
- **Python Target**: Python 3.14 with explicit type annotations on all public functions, methods, and attributes.
- **Data Modeling**: `enum.StrEnum` for enumerations and `pydantic.BaseModel` for structured records with strict field containment (`extra="forbid"`).
- **Exact Arithmetic**: Strictly integer arithmetic (`int`, floor division `// 10_000`) for all monetary cent and basis-point calculations; `float` is forbidden.
- **Control Flow & Cohesion**: Asset-class basis-point weights are stored in a lookup table (`Mapping[AssetClass, int]`) rather than `if/elif` chains; `MarginPolicyEvaluator` focuses solely on margin policy evaluation.
- **Fault Handling**: Descriptive `ValueError` exceptions are raised on invalid policy parameters or negative loan amounts.

---

## 2. Public Module, Type, and Function Signatures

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
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    asset_class: AssetClass
    market_value_cents: int = Field(ge=0)

class MarginSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_collateral_cents: int
    required_margin_cents: int
    shortfall_cents: int
    status: MarginStatus
```

#### Asset Class Collateral Weight Lookup Table (Basis Points)
| `AssetClass` | String Value | Collateral Weight (bps) |
| :--- | :--- | ---: |
| `AssetClass.CASH` | `"cash"` | `10_000` |
| `AssetClass.TREASURY` | `"treasury"` | `9_500` |
| `AssetClass.CORP_BOND` | `"corp_bond"` | `8_000` |
| `AssetClass.EQUITY` | `"equity"` | `7_000` |
| `AssetClass.CRYPTO` | `"crypto"` | `4_000` |

### 2.2 `src/margin_engine/evaluator.py`

```python
from margin_engine.contracts import CollateralPosition, MarginSnapshot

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

### US-1: Collateral Valuation with Asset-Class Haircuts
**As a** Risk Analyst,  
**I want** each collateral position's market value in cents to be weighted by its asset class's exact basis-point factor using integer arithmetic,  
**so that** effective collateral is deterministic, reproducible, and free of floating-point rounding drift.

### US-2: Margin Policy Threshold Evaluation
**As a** Margin Operations Engineer,  
**I want** to configure a `MarginPolicyEvaluator` with a maintenance requirement (`maintenance_bps`) and an optional warning buffer (`warning_buffer_bps`) and evaluate a portfolio against a loan balance,  
**so that** accounts are accurately classified as `HEALTHY`, `WARNING`, or `LIQUIDATE` with exact shortfall amounts.

### US-3: Input Validation and Schema Containment
**As a** Platform Security Engineer,  
**I want** invalid collateral positions, unexpected input fields, out-of-range basis-point parameters, and negative loan balances to be rejected immediately with clear validation errors,  
**so that** corrupted or malicious inputs cannot silently produce erroneous liquidation or health decisions.

---

## 4. EARS Requirements

### REQ-1: Domain Contracts & Strict Modeling
- **REQ-1.1**: THE SYSTEM SHALL define `AssetClass(StrEnum)` with exact members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-1.2**: THE SYSTEM SHALL define `MarginStatus(StrEnum)` with exact members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-1.3**: THE SYSTEM SHALL define `CollateralPosition(BaseModel)` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `>= 0`.
- **REQ-1.4**: THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.
- **REQ-1.5**: WHEN a `CollateralPosition` or `MarginSnapshot` is instantiated with unexpected extra fields, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError`.
- **REQ-1.6**: WHEN a `CollateralPosition` is instantiated with `market_value_cents < 0`, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError`.

### REQ-2: Policy Evaluator Initialization
- **REQ-2.1**: WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside the closed integer range `[1, 10_000]` (or a boolean value), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-2.2**: WHEN `MarginPolicyEvaluator` is initialized with `warning_buffer_bps` outside the closed integer range `[0, 10_000]` (or a boolean value), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-2.3**: WHEN `warning_buffer_bps` is omitted, THE SYSTEM SHALL default `warning_buffer_bps` to `0`.

### REQ-3: Exact Integer Margin Calculation
- **REQ-3.1**: WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0` (or a boolean value), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-3.2**: WHEN `evaluate(positions, loan_cents)` computes effective collateral, THE SYSTEM SHALL resolve each position's basis-point weight via a lookup table mapping `AssetClass` to its integer basis points (`CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, `CRYPTO: 4_000`) and compute `effective_collateral_cents = sum((p.market_value_cents * bps) // 10_000 for p in positions)` using exact integer arithmetic.
- **REQ-3.3**: WHEN `evaluate(positions, loan_cents)` computes margin thresholds, THE SYSTEM SHALL calculate:
  - `required_margin_cents = (loan_cents * maintenance_bps) // 10_000`
  - `warning_margin_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`
  - `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`
- **REQ-3.4**: THE SYSTEM SHALL NOT use floating-point (`float`) arithmetic at any point in collateral, threshold, or shortfall calculations.

### REQ-4: Margin Status Classification
- **REQ-4.1**: IF `effective_collateral_cents < required_margin_cents`, THEN THE SYSTEM SHALL set `status` to `MarginStatus.LIQUIDATE`.
- **REQ-4.2**: IF `required_margin_cents <= effective_collateral_cents < warning_margin_cents`, THEN THE SYSTEM SHALL set `status` to `MarginStatus.WARNING`.
- **REQ-4.3**: IF `effective_collateral_cents >= warning_margin_cents`, THEN THE SYSTEM SHALL set `status` to `MarginStatus.HEALTHY`.

---

## 5. Acceptance Scenarios

#### Scenario: Multi-asset healthy portfolio evaluation
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** positions:
  - `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=100_000)`
  - `CollateralPosition(symbol="UST10Y", asset_class=AssetClass.TREASURY, market_value_cents=100_000)`
  - `CollateralPosition(symbol="ACME5Y", asset_class=AssetClass.CORP_BOND, market_value_cents=100_000)`
  - `CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=100_000)`
  - `CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000)`
- **WHEN** `evaluate(positions, loan_cents=400_000)` is called
- **THEN** `effective_collateral_cents` equals `100_000 + 95_000 + 80_000 + 70_000 + 40_000` (`385_000`)
- **AND** `required_margin_cents` equals `(400_000 * 8_000) // 10_000` (`320_000`)
- **AND** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.HEALTHY` (since `385_000 >= 340_000`).

#### Scenario: Portfolio in WARNING band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=1_000)`
- **AND** a single position `CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=120_000)` (`eff = 84_000`)
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req = 80_000`, `warn = 90_000`)
- **THEN** `effective_collateral_cents` equals `84_000`
- **AND** `required_margin_cents` equals `80_000`
- **AND** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.WARNING`.

#### Scenario: Portfolio exactly at required margin with positive warning buffer
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a single position `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=80_000)` (`eff = 80_000`)
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req = 80_000`, `warn = 85_000`)
- **THEN** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.WARNING`.

#### Scenario: Portfolio exactly at warning threshold is HEALTHY
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a single position `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=85_000)` (`eff = 85_000`)
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req = 80_000`, `warn = 85_000`)
- **THEN** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.HEALTHY`.

#### Scenario: Portfolio in LIQUIDATE state with positive shortfall
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a single position `CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=100_000)` (`eff = 40_000`)
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req = 80_000`)
- **THEN** `effective_collateral_cents` equals `40_000`
- **AND** `required_margin_cents` equals `80_000`
- **AND** `shortfall_cents` equals `40_000`
- **AND** `status` equals `MarginStatus.LIQUIDATE`.

#### Scenario: Zero warning buffer eliminates WARNING band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)` (default `warning_buffer_bps=0`)
- **AND** a single position `CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=50_000)`
- **WHEN** `evaluate(positions, loan_cents=100_000)` is called (`req = 50_000`, `warn = 50_000`)
- **THEN** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.HEALTHY`.

#### Scenario: Per-position integer floor truncation
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=10_000)`
- **AND** two positions of `AssetClass.TREASURY` (`9_500` bps) each with `market_value_cents=1`
- **WHEN** `evaluate(positions, loan_cents=0)` is called
- **THEN** each position contributes `(1 * 9_500) // 10_000 = 0`, so `effective_collateral_cents` equals `0`
- **AND** `required_margin_cents` equals `0`
- **AND** `shortfall_cents` equals `0`
- **AND** `status` equals `MarginStatus.HEALTHY`.

#### Scenario: Empty positions tuple with zero and non-zero loan
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)`
- **WHEN** `evaluate((), loan_cents=0)` is called
- **THEN** `MarginSnapshot(effective_collateral_cents=0, required_margin_cents=0, shortfall_cents=0, status=MarginStatus.HEALTHY)` is returned.
- **WHEN** `evaluate((), loan_cents=10_000)` is called
- **THEN** `MarginSnapshot(effective_collateral_cents=0, required_margin_cents=5_000, shortfall_cents=5_000, status=MarginStatus.LIQUIDATE)` is returned.

#### Scenario: Invalid policy parameters raise ValueError
- **GIVEN** invalid parameters `maintenance_bps=0`, `maintenance_bps=10_001`, `warning_buffer_bps=-1`, or `warning_buffer_bps=10_001`
- **WHEN** `MarginPolicyEvaluator(...)` is instantiated
- **THEN** a `ValueError` is raised.

#### Scenario: Negative loan_cents raises ValueError
- **GIVEN** a valid `MarginPolicyEvaluator(maintenance_bps=5_000)`
- **WHEN** `evaluate((), loan_cents=-1)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Invalid CollateralPosition inputs are rejected
- **GIVEN** `market_value_cents=-100` or an unexpected extra keyword argument `unknown_field=1`
- **WHEN** `CollateralPosition(...)` is instantiated
- **THEN** a Pydantic `ValidationError` is raised.
