# Specification: Margin Policy Engine

## Overview

The Margin Policy Engine evaluates collateralized loan accounts using exact integer basis-point (bps) arithmetic in Python 3.14. It defines typed data contracts for collateral assets and margin snapshots, and provides a policy evaluator that computes haircut-adjusted effective collateral, required maintenance margin, warning thresholds, margin shortfalls, and account health status without floating-point arithmetic.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## User Stories

### US-1: Collateral Valuation & Contracts
As a Risk Engineer, I want strongly typed collateral position and margin snapshot contracts with deterministic basis-point haircuts per asset class, so that portfolio valuations are consistent, validated, and free of floating-point rounding errors.

### US-2: Margin Policy Evaluation
As a Margin Operations Analyst, I want to evaluate a tuple of collateral positions against a loan amount using configurable maintenance and warning buffer basis points, so that accounts can be accurately classified as `HEALTHY`, `WARNING`, or `LIQUIDATE` with exact shortfall amounts.

### US-3: Input Validation & Policy Bounds
As a Platform Maintainer, I want invalid policy parameters, negative monetary values, and malformed fields to be rejected immediately, so that downstream risk workflows never operate on corrupted or out-of-range margin state.

---

## Public Module, Type, and Function Signatures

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
    def __init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None:
        ...

    def evaluate(
        self,
        positions: tuple[CollateralPosition, ...],
        loan_cents: int,
    ) -> MarginSnapshot:
        ...
```

---

## EARS Requirements

### REQ-1: Asset Class Haircut Mapping
- WHEN mapping an `AssetClass` member to its collateral weight in basis points, THE SYSTEM SHALL use a lookup table yielding `10_000` for `AssetClass.CASH`, `9_500` for `AssetClass.TREASURY`, `8_000` for `AssetClass.CORP_BOND`, `7_000` for `AssetClass.EQUITY`, and `4_000` for `AssetClass.CRYPTO`.

### REQ-2: Contract Validation
- WHEN constructing `CollateralPosition`, THE SYSTEM SHALL require `symbol` (`str`), `asset_class` (`AssetClass`), and `market_value_cents` (`int >= 0`), and SHALL reject negative `market_value_cents` or unknown `asset_class` values.
- WHEN constructing `MarginSnapshot`, THE SYSTEM SHALL record `effective_collateral_cents` (`int`), `required_margin_cents` (`int`), `shortfall_cents` (`int`), and `status` (`MarginStatus`).

### REQ-3: Evaluator Policy Initialization
- WHEN initializing `MarginPolicyEvaluator(maintenance_bps, warning_buffer_bps=0)`, THE SYSTEM SHALL validate that `maintenance_bps` is an integer in `1..10_000` inclusive and `warning_buffer_bps` is an integer in `0..10_000` inclusive.
- IF `maintenance_bps` is outside `1..10_000` or `warning_buffer_bps` is outside `0..10_000`, THEN THE SYSTEM SHALL raise `ValueError`.

### REQ-4: Exact Integer Margin Evaluation
- WHEN `evaluate(positions, loan_cents)` is called with `loan_cents < 0`, THE SYSTEM SHALL raise `ValueError`.
- WHEN `evaluate(positions, loan_cents)` is called with valid inputs (`loan_cents >= 0`), THE SYSTEM SHALL compute:
  - `effective_collateral_cents = sum((p.market_value_cents * bps) // 10_000 for p in positions)` using exact integer floor division.
  - `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` using exact integer floor division.
  - `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer floor division.
  - `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- THE SYSTEM SHALL NOT use floating-point (`float`) arithmetic in any monetary or basis-point calculation.

### REQ-5: Margin Status Classification
- WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status` to `MarginStatus.LIQUIDATE`.
- WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL set `status` to `MarginStatus.WARNING`.
- WHEN `effective_collateral_cents >= warning_threshold_cents`, THE SYSTEM SHALL set `status` to `MarginStatus.HEALTHY`.

---

## Acceptance Scenarios

#### Scenario: Healthy account with mixed collateral and warning buffer
GIVEN a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
AND collateral positions `CASH` of `40_000` cents (`eff = 40_000`) and `EQUITY` of `50_000` cents (`eff = 35_000`), totaling `75_000` effective cents
AND `loan_cents = 100_000`
WHEN `evaluate(positions, loan_cents)` is called
THEN `required_margin_cents` is `50_000` and `warning_threshold_cents` is `60_000`
AND `shortfall_cents` is `0`
AND `status` is `MarginStatus.HEALTHY`.

#### Scenario: Warning state when effective collateral is between required and warning threshold
GIVEN a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
AND a `TREASURY` position with `market_value_cents = 58_000` (`eff = (58_000 * 9_500) // 10_000 = 55_100`)
AND `loan_cents = 100_000` (`req = 50_000`, `warn = 60_000`)
WHEN `evaluate(positions, loan_cents)` is called
THEN `effective_collateral_cents` is `55_100`
AND `required_margin_cents` is `50_000`
AND `shortfall_cents` is `0`
AND `status` is `MarginStatus.WARNING`.

#### Scenario: Liquidate state when effective collateral is below required margin
GIVEN a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
AND a `CRYPTO` position with `market_value_cents = 100_000` (`eff = 40_000`)
AND `loan_cents = 100_000` (`req = 80_000`, `warn = 85_000`)
WHEN `evaluate(positions, loan_cents)` is called
THEN `effective_collateral_cents` is `40_000`
AND `required_margin_cents` is `80_000`
AND `shortfall_cents` is `40_000`
AND `status` is `MarginStatus.LIQUIDATE`.

#### Scenario: Exact boundary equality with warning_buffer_bps = 0
GIVEN a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
AND a `CASH` position with `market_value_cents = 50_000` (`eff = 50_000`)
AND `loan_cents = 100_000` (`req = 50_000`, `warn = 50_000`)
WHEN `evaluate(positions, loan_cents)` is called
THEN `shortfall_cents` is `0`
AND `status` is `MarginStatus.HEALTHY`.

#### Scenario: Empty collateral tuple and zero loan
GIVEN a `MarginPolicyEvaluator(maintenance_bps=5_000)`
AND `positions = ()` and `loan_cents = 0`
WHEN `evaluate(positions, loan_cents)` is called
THEN `effective_collateral_cents` is `0`, `required_margin_cents` is `0`, `shortfall_cents` is `0`
AND `status` is `MarginStatus.HEALTHY`.

#### Scenario: Integer floor division truncation without floating-point drift
GIVEN a `MarginPolicyEvaluator(maintenance_bps=3_333)`
AND a `CORP_BOND` position with `market_value_cents = 1` (`eff = (1 * 8_000) // 10_000 = 0`)
AND `loan_cents = 1` (`req = (1 * 3_333) // 10_000 = 0`)
WHEN `evaluate(positions, loan_cents)` is called
THEN `effective_collateral_cents` is `0` and `required_margin_cents` is `0`
AND `status` is `MarginStatus.HEALTHY`.

#### Scenario: Invalid policy bounds or negative loan raise ValueError
GIVEN invalid `maintenance_bps` (`0` or `10_001`) or invalid `warning_buffer_bps` (`-1` or `10_001`)
WHEN `MarginPolicyEvaluator` is instantiated
THEN a `ValueError` is raised
AND WHEN `evaluate((), -1)` is called on a valid `MarginPolicyEvaluator`
THEN a `ValueError` is raised.
