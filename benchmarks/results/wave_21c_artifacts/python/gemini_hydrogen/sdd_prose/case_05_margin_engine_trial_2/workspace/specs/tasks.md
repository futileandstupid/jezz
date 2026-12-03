# tasks.md
# Implementation Tasks: Margin Policy Engine

## Phase 1: Package & Domain Contracts

- [x] 1.1 Create `src/margin_engine/__init__.py` to initialize the `margin_engine` package.
- [x] 1.2 Implement `AssetClass` (`StrEnum` with `CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, `CRYPTO = "crypto"`) and `MarginStatus` (`StrEnum` with `HEALTHY = "healthy"`, `WARNING = "warning"`, `LIQUIDATE = "liquidate"`) in `src/margin_engine/contracts.py` (REQ-1, REQ-2).
- [x] 1.3 Implement immutable Pydantic v2 models `CollateralPosition` and `MarginSnapshot` in `src/margin_engine/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `market_value_cents: int = Field(ge=0)`, and exact field annotations (REQ-3, REQ-4).

## Phase 2: Margin Policy Evaluator

- [x] 2.1 Define `BPS_DENOMINATOR: int = 10_000` and the `ASSET_CLASS_WEIGHT_BPS: dict[AssetClass, int]` lookup table in `src/margin_engine/evaluator.py` mapping every `AssetClass` member to its basis-point weight (REQ-7).
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, raising `ValueError` if `maintenance_bps` is not an `int` (excluding `bool`) in `[1, 10_000]` or `warning_buffer_bps` is not an `int` (excluding `bool`) in `[0, 10_000]` (REQ-5).
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py` to validate `loan_cents >= 0` (excluding `bool`/non-`int`), compute `effective_collateral_cents`, `required_margin_cents`, and `warn_threshold_cents` via exact integer floor division (`// 10_000`), compute `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`, and classify `MarginStatus` (`LIQUIDATE`, `WARNING`, `HEALTHY`) (REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11, REQ-12).

## Phase 3: Unit Tests & Verification

- [x] 3.1 Write `pytest` tests in `tests/test_margin_engine.py` verifying `AssetClass` and `MarginStatus` string values, `CollateralPosition` validation (`market_value_cents >= 0`, `extra="forbid"`), and `MarginSnapshot` immutability and extra-field rejection (REQ-1, REQ-2, REQ-3, REQ-4).
- [x] 3.2 Write `pytest` tests in `tests/test_margin_engine.py` verifying `ValueError` on invalid `maintenance_bps` (`0`, `10_001`, `bool`/non-`int`), `warning_buffer_bps` (`-1`, `10_001`, `bool`/non-`int`), and `loan_cents` (`-1`, `bool`/non-`int`) (REQ-5, REQ-6).
- [x] 3.3 Write `pytest` tests in `tests/test_margin_engine.py` covering all acceptance scenarios: healthy portfolio (`CASH` + `EQUITY`), warning band (`CORP_BOND`), liquidation breach (`CRYPTO`), exact integer floor division and boundary equality (`TREASURY` with `warning_buffer_bps=0`), and zero loan with empty positions `evaluate((), 0)` (REQ-7, REQ-8, REQ-9, REQ-10, REQ-11, REQ-12).
- [x] 3.4 Run `pytest` against `tests/test_margin_engine.py` and verify all test cases pass.