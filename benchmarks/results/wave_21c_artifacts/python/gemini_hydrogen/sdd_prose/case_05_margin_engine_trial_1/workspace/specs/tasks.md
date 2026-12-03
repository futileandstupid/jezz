# tasks.md
# Implementation Tasks: Margin Policy Engine (`margin_engine`)

## 1. Package Setup & Domain Contracts (`src/margin_engine/contracts.py`)

- [x] 1.1 Create `src/margin_engine/__init__.py` package marker (if not present) to make `margin_engine` importable.
- [x] 1.2 Implement `AssetClass(StrEnum)` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) and `MarginStatus(StrEnum)` (`HEALTHY`, `WARNING`, `LIQUIDATE`) in `src/margin_engine/contracts.py`.
- [x] 1.3 Implement Pydantic v2 models `CollateralPosition` (`symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot` (`effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`) in `src/margin_engine/contracts.py`.
- [x] 1.4 Define the `ADVANCE_RATE_BPS: dict[AssetClass, int]` lookup table in `src/margin_engine/contracts.py` mapping `CASH -> 10_000`, `TREASURY -> 9_500`, `CORP_BOND -> 8_000`, `EQUITY -> 7_000`, and `CRYPTO -> 4_000`.

## 2. Margin Policy Evaluator (`src/margin_engine/evaluator.py`)

- [x] 2.1 Define `BPS_DENOMINATOR: int = 10_000` and `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating `1 <= maintenance_bps <= 10_000` and `0 <= warning_buffer_bps <= 10_000` (raising `ValueError` otherwise).
- [x] 2.2 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` with `loan_cents < 0` validation raising `ValueError`.
- [x] 2.3 Implement exact integer floor arithmetic in `evaluate` for per-position `effective_collateral_cents`, `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)` using `ADVANCE_RATE_BPS` without any `float` arithmetic.
- [x] 2.4 Implement `MarginStatus` classification (`LIQUIDATE` when `effective_collateral_cents < required_margin_cents`, `WARNING` when `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, and `HEALTHY` when `effective_collateral_cents >= warning_threshold_cents`) and return `MarginSnapshot`.

## 3. Unit Testing & Verification (`tests/test_margin_engine.py`)

- [x] 3.1 Add `pytest` tests in `tests/test_margin_engine.py` verifying `CollateralPosition` and `MarginSnapshot` construction, `ADVANCE_RATE_BPS` coverage for all `AssetClass` members, and `ValidationError` on negative `market_value_cents` or invalid `asset_class`.
- [x] 3.2 Add `pytest` tests verifying `MarginPolicyEvaluator` initialization boundary values (`maintenance_bps` in `{1, 10_000}`, `warning_buffer_bps` in `{0, 10_000}`) and `ValueError` on invalid ranges (`maintenance_bps` in `{0, -1, 10_001}`, `warning_buffer_bps` in `{-1, 10_001}`).
- [x] 3.3 Add `pytest` tests covering all acceptance scenarios: healthy diversified portfolio (`CASH` + `EQUITY`), warning state (`shortfall_cents == 0`), liquidation state with positive `shortfall_cents`, exact boundary equality (`warning_buffer_bps = 0` and `warning_buffer_bps > 0`), per-position integer floor truncation (`TREASURY` `1` cent positions), empty positions tuple with `loan_cents = 0`, and `ValueError` for `loan_cents < 0`.
- [x] 3.4 Run `pytest` on `tests/test_margin_engine.py` and verify all tests pass with strict integer arithmetic.
