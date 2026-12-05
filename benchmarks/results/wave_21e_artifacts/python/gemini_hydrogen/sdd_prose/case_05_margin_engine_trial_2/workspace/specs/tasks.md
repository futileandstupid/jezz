# tasks.md
# Implementation Tasks: Margin Policy Engine

## Phase 1: Package Setup

- [ ] 1.1 Create `src/margin_engine/__init__.py` as the package marker and export the public contracts (`AssetClass`, `CollateralPosition`, `MarginSnapshot`, `MarginStatus`, `ASSET_CLASS_HAIRCUT_BPS`, `BPS_DENOMINATOR`) and `MarginPolicyEvaluator`.

## Phase 2: Data Contracts & Haircut Lookup (`src/margin_engine/contracts.py`)

- [ ] 2.1 Define `BPS_DENOMINATOR: Final[int] = 10_000`, `AssetClass(StrEnum)` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`), `ASSET_CLASS_HAIRCUT_BPS: Final[dict[AssetClass, int]]` lookup table, and `MarginStatus(StrEnum)` (`HEALTHY`, `WARNING`, `LIQUIDATE`) in `src/margin_engine/contracts.py`.
- [ ] 2.2 Implement `CollateralPosition(BaseModel)` and `MarginSnapshot(BaseModel)` in `src/margin_engine/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, exact field types, and `market_value_cents: int = Field(ge=0)`.

## Phase 3: Margin Policy Evaluator (`src/margin_engine/evaluator.py`)

- [ ] 3.1 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating that both parameters are `int` (excluding `bool`) within `1..10_000` for `maintenance_bps` and `0..10_000` for `warning_buffer_bps`, raising `ValueError` otherwise.
- [ ] 3.2 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py` with non-negative `int` (non-`bool`) validation on `loan_cents`, exact integer floor-division (`// BPS_DENOMINATOR`) for per-position effective collateral, required margin, warning threshold, and `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`, and `MarginStatus` classification (`LIQUIDATE`, `WARNING`, `HEALTHY`) without any floating-point arithmetic.

## Phase 4: Unit Tests & Verification (`tests/test_margin_engine.py`)

- [ ] 4.1 Add `pytest` tests in `tests/test_margin_engine.py` verifying `ASSET_CLASS_HAIRCUT_BPS` values for all five `AssetClass` members and contract validation (`ValidationError` on negative `market_value_cents`, unknown `asset_class`, and unexpected extra fields on `CollateralPosition` and `MarginSnapshot`).
- [ ] 4.2 Add `pytest` tests in `tests/test_margin_engine.py` verifying `MarginPolicyEvaluator` bounds validation (`ValueError` on `maintenance_bps` outside `1..10_000`, `warning_buffer_bps` outside `0..10_000`, `bool` inputs, and `loan_cents < 0`; acceptance of boundary values `1`, `10_000`, `0`).
- [ ] 4.3 Add `pytest` tests in `tests/test_margin_engine.py` covering all acceptance scenarios: `HEALTHY` mixed collateral (`CASH` + `EQUITY`), `WARNING` state (`TREASURY`), `LIQUIDATE` state (`CRYPTO`) with exact `shortfall_cents`, exact boundary equality when `warning_buffer_bps=0`, empty `positions=()` with `loan_cents=0`, and integer floor-division truncation (`market_value_cents=1`, `loan_cents=1`, `maintenance_bps=3_333`) without floating-point drift.
- [ ] 4.4 Run `pytest tests/test_margin_engine.py` and confirm all unit and boundary tests pass.
