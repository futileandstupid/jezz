# Margin Engine Specification (`spec.md`)

## 1. Overview

The `margin_engine` package provides deterministic, exact-integer collateral valuation and margin policy evaluation for lending portfolios. All monetary values are represented in integer cents and all haircut/margin rates are represented in integer basis points (bps, where `10_000 bps == 100%`), strictly avoiding floating-point arithmetic.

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

**Asset Class Haircut / Advance-Rate Lookup Table (basis points):**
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

**Parameter & Calculation Rules:**
- `maintenance_bps`: integer in `1..10_000` inclusive.
- `warning_buffer_bps`: integer in `0..10_000` inclusive (default `0`).
- `loan_cents`: integer `>= 0`.
- `effective_collateral_cents` (`eff`): `sum((p.market_value_cents * bps) // 10_000 for p in positions)`
- `required_margin_cents` (`req`): `(loan_cents * maintenance_bps) // 10_000`
- `warning_threshold_cents` (`warn`): `(loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000`
- `shortfall_cents`: `max(0, req - eff)`
- `status`:
  - `MarginStatus.LIQUIDATE` if `eff < req`
  - `MarginStatus.WARNING` if `req <= eff < warn`
  - `MarginStatus.HEALTHY` otherwise (`eff >= warn`)

---

## 3. Persona User Stories

- **US-1 (Risk Analyst — Collateral Haircuts):** As a risk analyst, I want each collateral position valued using an exact asset-class basis-point weight via integer floor division, so that portfolio effective collateral never suffers from floating-point rounding drift.
- **US-2 (Margin Officer — Policy Thresholds):** As a margin officer, I want to configure `MarginPolicyEvaluator` with explicit `maintenance_bps` and optional `warning_buffer_bps`, so that accounts are classified deterministically as `HEALTHY`, `WARNING`, or `LIQUIDATE`.
- **US-3 (Operations Engineer — Input Validation):** As an operations engineer, I want invalid basis-point parameters, negative monetary amounts, and unexpected JSON fields to be rejected immediately with clear validation errors, so that corrupted state cannot enter margin calculations.

---

## 4. EARS Requirements

- **REQ-1 (Exact Collateral Valuation):** WHEN `MarginPolicyEvaluator.evaluate` receives a tuple of `CollateralPosition` items, THE SYSTEM SHALL compute `effective_collateral_cents` as the sum of `(p.market_value_cents * bps) // 10_000` for each position using the `AssetClass` basis-point lookup table (`CASH=10_000`, `TREASURY=9_500`, `CORP_BOND=8_000`, `EQUITY=7_000`, `CRYPTO=4_000`).
- **REQ-2 (Exact Margin & Warning Thresholds):** WHEN `MarginPolicyEvaluator.evaluate` is called with `loan_cents >= 0`, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` and `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using integer arithmetic.
- **REQ-3 (Shortfall & Status Classification):** WHEN `effective_collateral_cents` and `required_margin_cents` are computed, THE SYSTEM SHALL set `shortfall_cents = max(0, req - eff)` and set `status` to `MarginStatus.LIQUIDATE` if `eff < req`, `MarginStatus.WARNING` if `req <= eff < warn`, or `MarginStatus.HEALTHY` otherwise.
- **REQ-4 (Policy Parameter Bounds):** WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` outside `1..10_000` or `warning_buffer_bps` outside `0..10_000` (or non-integer/bool values), THE SYSTEM SHALL raise a `ValueError`.
- **REQ-5 (Contract & Input Validation):** WHEN `CollateralPosition` is constructed with `market_value_cents < 0` or unexpected fields, OR WHEN `evaluate` is called with `loan_cents < 0`, THE SYSTEM SHALL raise a validation error / `ValueError`.
- **REQ-6 (Empty Portfolio & Zero Loan):** WHEN `positions` is empty `()` or `loan_cents == 0`, THE SYSTEM SHALL evaluate `eff == 0` (for empty positions) and `req == 0, warn == 0` (for zero loan) without error.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio across mixed asset classes
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `(CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000), CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=10_000))`
- **AND** `loan_cents = 20_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 14_000` (`10_000 + 4_000`)
- **AND** `required_margin_cents == 10_000` (`(20_000 * 5_000) // 10_000`)
- **AND** `warn == 12_000` (`(20_000 * 6_000) // 10_000`)
- **AND** `shortfall_cents == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Warning band triggers when effective collateral is between required and warning thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** position `(CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=15_000),)` (`eff == 10_500`)
- **AND** `loan_cents = 20_000` (`req == 10_000`, `warn == 12_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `shortfall_cents == 0`
- **AND** `status == MarginStatus.WARNING`

#### Scenario: Liquidation triggers with exact shortfall when effective collateral is below required margin
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=0)`
- **AND** position `(CollateralPosition(symbol="BOND", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000),)` (`eff == 8_000`)
- **AND** `loan_cents = 15_000` (`req == 12_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `shortfall_cents == 4_000`
- **AND** `status == MarginStatus.LIQUIDATE`

#### Scenario: Exact integer floor division truncates fractional cents
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)`
- **AND** position `(CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=3),)`
- **AND** `loan_cents = 1`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == (3 * 9_500) // 10_000 == 2`
- **AND** `required_margin_cents == (1 * 5_000) // 10_000 == 0`
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Zero warning buffer collapses warning band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** `eff == req` (`10_000 == 10_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `req <= eff < warn` is false (`10_000 < 10_000` is false)
- **AND** `status == MarginStatus.HEALTHY`

#### Scenario: Invalid inputs are rejected
- **GIVEN** `maintenance_bps = 0` or `maintenance_bps = 10_001` or `warning_buffer_bps = -1` or `warning_buffer_bps = 10_001`
- **WHEN** `MarginPolicyEvaluator` is instantiated
- **THEN** a `ValueError` is raised
- **AND GIVEN** `CollateralPosition` with `market_value_cents = -1` or `evaluate(..., loan_cents=-1)`
- **WHEN** constructed or called
- **THEN** a validation error / `ValueError` is raised
