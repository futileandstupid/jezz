# Tasks: Margin Policy Engine (`margin_engine`)

## Phase 1: Data Contracts & Weight Lookup (`src/margin_engine/contracts.py`)

- [x] 1.1 Create `src/margin_engine/contracts.py` defining `BPS_SCALE: Final[int] = 10_000`, `AssetClass(StrEnum)` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`), and `MarginStatus(StrEnum)` (`HEALTHY`, `WARNING`, `LIQUIDATE`) per REQ-01 and REQ-02.
- [x] 1.2 Define the immutable `ASSET_CLASS_WEIGHT_BPS: Final[Mapping[AssetClass, int]]` lookup table using `MappingProxyType` mapping `CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, and `CRYPTO: 4_000` per REQ-11.
- [x] 1.3 Define `CollateralPosition(BaseModel)` (with `symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot(BaseModel)` (with `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`), both configured with `model_config = ConfigDict(extra="forbid")` per REQ-03 through REQ-06.

## Phase 2: Policy Evaluator & Package Exports (`src/margin_engine/evaluator.py`, `src/margin_engine/__init__.py`)

- [x] 2.1 Implement `_validate_int_range` in `src/margin_engine/evaluator.py` to verify true `int` inputs (explicitly excluding `bool` and non-integers) within inclusive bounds and raise descriptive `ValueError` exceptions per REQ-07, REQ-08, and REQ-10.
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` validating `maintenance_bps` in `1..10_000` and `warning_buffer_bps` in `0..10_000` (defaulting to `0`), plus read-only `maintenance_bps` and `warning_buffer_bps` properties per REQ-07 through REQ-09.
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` validating `loan_cents >= 0`, computing per-position floor-divided effective collateral via `ASSET_CLASS_WEIGHT_BPS`, computing `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents` with exact integer arithmetic (`// 10_000`), classifying `LIQUIDATE` / `WARNING` / `HEALTHY`, and returning `MarginSnapshot` per REQ-10 through REQ-17.
- [x] 2.4 Create `src/margin_engine/__init__.py` re-exporting `AssetClass`, `MarginStatus`, `ASSET_CLASS_WEIGHT_BPS`, `CollateralPosition`, `MarginSnapshot`, and `MarginPolicyEvaluator` in `__all__`.

## Phase 3: Unit Testing & Verification (`tests/test_margin_engine.py`)

- [x] 3.1 Add contract and schema tests in `tests/test_margin_engine.py` verifying `AssetClass` and `MarginStatus` enum values, `ASSET_CLASS_WEIGHT_BPS` weights and immutability, `CollateralPosition` acceptance of `market_value_cents == 0` and rejection of `< 0`, and `ValidationError` on unexpected extra fields for `CollateralPosition` and `MarginSnapshot` (REQ-01 through REQ-06, REQ-11).
- [x] 3.2 Add `MarginPolicyEvaluator` initialization guardrail tests covering valid boundary thresholds (`maintenance_bps` in `{1, 10_000}`, `warning_buffer_bps` in `{0, 10_000}`, omitted default `0`) and parametrized invalid values (`0`, `-1`, `10_001`, `True`, `False`, `float`, `str`, `None`) raising `ValueError` (REQ-07 through REQ-09).
- [x] 3.3 Add `evaluate` tests covering mixed-asset healthy portfolios, warning band classification, exact boundary equalities at `required_margin_cents` (`WARNING` when `warning_buffer_bps > 0`, `HEALTHY` when `warning_buffer_bps == 0`) and `warning_threshold_cents` (`HEALTHY`), liquidation shortfall calculation, per-position floor division truncation (`(101 * 9_500) // 10_000 == 95` per position totaling `190`), empty `positions` with `loan_cents == 0` and `loan_cents > 0`, and invalid `loan_cents` (`-1`, `True`, `False`, `float`, `str`) raising `ValueError` (REQ-10 through REQ-17).
- [x] 3.4 Run `pytest` on `tests/test_margin_engine.py` to confirm all tests pass and verify zero floating-point arithmetic is used in `src/margin_engine/`.
