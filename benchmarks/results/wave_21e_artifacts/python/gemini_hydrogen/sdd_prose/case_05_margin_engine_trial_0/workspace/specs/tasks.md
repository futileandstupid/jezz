# tasks.md
# Margin Engine Implementation Tasks (`tasks.md`)

## 1. Package & Domain Contracts (`src/margin_engine/contracts.py`)

- [ ] 1.1 Create `src/margin_engine/__init__.py` as the package marker and export public symbols (`AssetClass`, `ASSET_WEIGHT_BPS`, `BPS_DENOMINATOR`, `CollateralPosition`, `MarginSnapshot`, `MarginStatus`, `MarginPolicyEvaluator`).
- [ ] 1.2 Implement `BPS_DENOMINATOR: int = 10_000`, `AssetClass(StrEnum)` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`), and immutable `ASSET_WEIGHT_BPS: MappingProxyType[AssetClass, int]` in `src/margin_engine/contracts.py` (REQ-1, REQ-2).
- [ ] 1.3 Implement `MarginStatus(StrEnum)` (`HEALTHY`, `WARNING`, `LIQUIDATE`) in `src/margin_engine/contracts.py` (REQ-3).
- [ ] 1.4 Implement `CollateralPosition(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int = Field(ge=0)` in `src/margin_engine/contracts.py` (REQ-4, REQ-5).
- [ ] 1.5 Implement `MarginSnapshot(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus` in `src/margin_engine/contracts.py` (REQ-5).

## 2. Margin Policy Evaluator (`src/margin_engine/evaluator.py`)

- [ ] 2.1 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating that `maintenance_bps` is a non-`bool` `int` in `1..10_000` and `warning_buffer_bps` is a non-`bool` `int` in `0..10_000`, raising descriptive `ValueError` otherwise (REQ-6).
- [ ] 2.2 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` input validation rejecting `bool` or negative `loan_cents < 0` with a descriptive `ValueError` (REQ-7).
- [ ] 2.3 Implement exact integer floor-division (`// BPS_DENOMINATOR`) calculations in `evaluate` for `effective_collateral_cents`, `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents` with zero `float` arithmetic (REQ-8).
- [ ] 2.4 Implement ordered status classification (`LIQUIDATE` when `effective_collateral_cents < required_margin_cents`, `WARNING` when `required_margin_cents <= effective_collateral_cents < warning_threshold_cents`, `HEALTHY` when `effective_collateral_cents >= warning_threshold_cents`) and return `MarginSnapshot` (REQ-9, REQ-10, REQ-11).

## 3. Unit Tests & Verification (`tests/test_margin_engine.py`)

- [ ] 3.1 Write unit tests verifying `AssetClass` and `MarginStatus` enum string values and `ASSET_WEIGHT_BPS` basis-point weights for all 5 asset classes (REQ-1, REQ-2, REQ-3).
- [ ] 3.2 Write unit tests verifying `CollateralPosition` and `MarginSnapshot` reject negative `market_value_cents`, unexpected extra fields (`extra="forbid"`), and malformed types with Pydantic `ValidationError` (REQ-4, REQ-5).
- [ ] 3.3 Write unit tests verifying `MarginPolicyEvaluator.__init__` and `evaluate` boundary and error handling (`maintenance_bps` at `0`, `10_001`, `-5`, `bool`; `warning_buffer_bps` at `-1`, `10_001`, `bool`; `loan_cents = -1` and `bool`; valid boundary values `1`, `10_000`, `0`) (REQ-6, REQ-7).
- [ ] 3.4 Write unit tests covering all `spec.md` acceptance scenarios and boundary conditions: multi-asset `HEALTHY`, `WARNING` band, `LIQUIDATE` with exact `shortfall_cents`, zero loan and empty positions `()`, integer truncation boundary (`10_001` `CORP_BOND` vs `24_003` loan at `3_333` bps), and exact equality at `required_margin_cents` and `warning_threshold_cents` (REQ-8, REQ-9, REQ-10, REQ-11).
- [ ] 3.5 Run `pytest tests/test_margin_engine.py` and confirm all tests pass, then update all checklist items in `tasks.md` from `- [ ]` to `- [x]`.