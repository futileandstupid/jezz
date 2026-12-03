# Specification: Margin Policy Engine (`margin_engine`)

## 1. Overview

This specification defines the contracts and margin policy evaluation engine for computing collateral haircuts, required maintenance margin, warning thresholds, margin shortfalls, and account margin status using exact integer arithmetic in Python 3.14.

### Target Files
- `src/margin_engine/contracts.py`
- `src/margin_engine/evaluator.py`
- `tests/test_margin_engine.py`

---

## 2. Persona User Stories

### US-1: Structured Margin Domain Contracts
**As a** risk engineering developer,  
**I want** strongly typed Pydantic models and `StrEnum` definitions for asset classes, margin statuses, collateral positions, and margin snapshots,  
**so that** downstream services and APIs share a validated, unambiguous schema that rejects malformed or unexpected payloads.

### US-2: Exact Integer Haircut & Margin Evaluation
**As a** brokerage risk manager,  
**I want** to evaluate a tuple of collateral positions against a loan balance using basis-point haircuts and configurable maintenance/warning thresholds in exact integer cents,  
**so that** margin calls and liquidation triggers are deterministic and free of floating-point rounding errors.

### US-3: Input Validation & Fault Containment
**As a** platform reliability engineer,  
**I want** invalid policy parameters, negative monetary values, and unexpected model fields to fail fast with descriptive errors,  
**so that** misconfigured margin policies or corrupted position feeds cannot silently produce incorrect risk states.

---

## 3. Public Module, Type, and Function Signatures

### Module: `src/margin_engine/contracts.py`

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

#### Collateral Weight Lookup Table (Basis Points)
Each `AssetClass` maps to an exact integer collateral weight in basis points (out of `10_000`) via a lookup table (no `if/elif` chains):

| `AssetClass` | String Value | Weight (`bps`) |
| --- | --- | --- |
| `AssetClass.CASH` | `"cash"` | `10_000` |
| `AssetClass.TREASURY` | `"treasury"` | `9_500` |
| `AssetClass.CORP_BOND` | `"corp_bond"` | `8_000` |
| `AssetClass.EQUITY` | `"equity"` | `7_000` |
| `AssetClass.CRYPTO` | `"crypto"` | `4_000` |

### Module: `src/margin_engine/evaluator.py`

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

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Data Contracts (`src/margin_engine/contracts.py`)
- **REQ-001**: THE SYSTEM SHALL define `AssetClass(StrEnum)` with exact members `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, and `CRYPTO = "crypto"`.
- **REQ-002**: THE SYSTEM SHALL define `MarginStatus(StrEnum)` with exact members `HEALTHY = "healthy"`, `WARNING = "warning"`, and `LIQUIDATE = "liquidate"`.
- **REQ-003**: THE SYSTEM SHALL define `CollateralPosition(BaseModel)` with fields `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int` constrained to `market_value_cents >= 0`.
- **REQ-004**: THE SYSTEM SHALL define `MarginSnapshot(BaseModel)` with fields `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus`.
- **REQ-005**: WHEN malformed data, negative `market_value_cents`, or unexpected extra fields are supplied to `CollateralPosition` or `MarginSnapshot`, THE SYSTEM SHALL reject the input by raising a Pydantic `ValidationError`.

### 4.2 Policy Configuration (`MarginPolicyEvaluator.__init__`)
- **REQ-006**: WHEN `MarginPolicyEvaluator` is initialized with `maintenance_bps` as an `int` outside the inclusive range `1..10_000` (or a boolean/non-integer), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-007**: WHEN `MarginPolicyEvaluator` is initialized with `warning_buffer_bps` as an `int` outside the inclusive range `0..10_000` (or a boolean/non-integer), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-008**: WHEN `warning_buffer_bps` is omitted during initialization, THE SYSTEM SHALL default `warning_buffer_bps` to `0`.

### 4.3 Margin Evaluation (`MarginPolicyEvaluator.evaluate`)
- **REQ-009**: WHEN `evaluate` is called with `loan_cents < 0` (or a boolean/non-integer), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-010**: WHEN `evaluate` computes effective collateral over `positions`, THE SYSTEM SHALL resolve each position's basis-point weight via a lookup table (`dict[AssetClass, int]`) and compute `effective_collateral_cents = sum((p.market_value_cents * bps) // 10_000 for p in positions)` using exact integer arithmetic with zero floating-point operations.
- **REQ-011**: WHEN `evaluate` computes margin thresholds, THE SYSTEM SHALL compute `required_margin_cents = (loan_cents * maintenance_bps) // 10_000` and `warning_threshold_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000` using exact integer floor division.
- **REQ-012**: WHEN `evaluate` computes shortfall, THE SYSTEM SHALL set `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`.
- **REQ-013**: WHEN `effective_collateral_cents < required_margin_cents`, THE SYSTEM SHALL set `status = MarginStatus.LIQUIDATE`.
- **REQ-014**: WHEN `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.WARNING`.
- **REQ-015**: WHEN `effective_collateral_cents >= warning_threshold_cents`, THE SYSTEM SHALL set `status = MarginStatus.HEALTHY`.
- **REQ-016**: THE SYSTEM SHALL avoid all floating-point arithmetic (`float`) across every monetary and basis-point calculation.

---

## 5. Acceptance Scenarios

#### Scenario: Healthy portfolio with mixed asset classes
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **AND** positions `((symbol="USD", asset_class=AssetClass.CASH, market_value_cents=10_000), (symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=10_000))`
- **AND** `loan_cents = 20_000`
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 17_000` (`10_000 + 7_000`), `required_margin_cents == 10_000`, `warning_threshold_cents == 12_000`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Warning band triggers when effective collateral is between required and warning thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=2_000)`
- **AND** a single position `(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=15_000)` (effective collateral `6_000`)
- **AND** `loan_cents = 10_000` (`required_margin_cents = 5_000`, `warning_threshold_cents = 7_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 6_000`, `required_margin_cents == 5_000`, `shortfall_cents == 0`, and `status == MarginStatus.WARNING`.

#### Scenario: Liquidation triggers with exact shortfall calculation
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=500)`
- **AND** a single position `(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=10_000)` (effective collateral `8_000`)
- **AND** `loan_cents = 12_500` (`required_margin_cents = 10_000`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 8_000`, `required_margin_cents == 10_000`, `shortfall_cents == 2_000`, and `status == MarginStatus.LIQUIDATE`.

#### Scenario: Exact boundary equality at required and warning thresholds
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)` and `loan_cents = 10_000` (`req = 5_000`, `warn = 6_000`)
- **WHEN** `effective_collateral_cents == 5_000`
- **THEN** `shortfall_cents == 0` and `status == MarginStatus.WARNING` (since `req <= eff < warn`).
- **WHEN** `effective_collateral_cents == 6_000`
- **THEN** `shortfall_cents == 0` and `status == MarginStatus.HEALTHY` (since `eff >= warn`).

#### Scenario: Zero warning buffer eliminates the warning band
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000)` (default `warning_buffer_bps=0`)
- **AND** `loan_cents = 10_000` (`req = 5_000`, `warn = 5_000`)
- **WHEN** `effective_collateral_cents == 5_000`
- **THEN** `shortfall_cents == 0` and `status == MarginStatus.HEALTHY`.

#### Scenario: Empty positions and zero loan
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)`
- **WHEN** `evaluate((), loan_cents=0)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Per-position integer floor truncation is preserved
- **GIVEN** a `MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)`
- **AND** two `TREASURY` positions each with `market_value_cents = 1` (`(1 * 9_500) // 10_000 == 0` each)
- **AND** `loan_cents = 1` (`(1 * 5_000) // 10_000 == 0`)
- **WHEN** `evaluate(positions, loan_cents)` is called
- **THEN** `effective_collateral_cents == 0`, `required_margin_cents == 0`, `shortfall_cents == 0`, and `status == MarginStatus.HEALTHY`.

#### Scenario: Invalid policy parameters and negative inputs raise descriptive errors
- **GIVEN** invalid inputs: `maintenance_bps=0`, `maintenance_bps=10_001`, `warning_buffer_bps=-1`, `warning_buffer_bps=10_001`, or `loan_cents=-1`
- **WHEN** initializing `MarginPolicyEvaluator` or calling `evaluate`
- **THEN** THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **WHEN** constructing `CollateralPosition` with `market_value_cents=-1` or an unexpected extra field
- **THEN** THE SYSTEM SHALL raise a Pydantic `ValidationError`.
