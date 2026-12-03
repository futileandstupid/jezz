# Implementation Tasks: Margin Policy Engine (`margin_engine`)

## Phase 1: Domain Contracts (`src/margin_engine/contracts.py`)

- [x] 1.1 Create `src/margin_engine/contracts.py` defining `AssetClass(StrEnum)` (`CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, `CRYPTO = "crypto"`) and `MarginStatus(StrEnum)` (`HEALTHY = "healthy"`, `WARNING = "warning"`, `LIQUIDATE = "liquidate"`) (REQ-01, REQ-02).
- [x] 1.2 Implement `CollateralPosition(BaseModel)` in `src/margin_engine/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)`, `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int = Field(ge=0)` (REQ-03, REQ-05, REQ-06).
- [x] 1.3 Implement `MarginSnapshot(BaseModel)` in `src/margin_engine/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)`, `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus` (REQ-04, REQ-05).

## Phase 2: Margin Policy Evaluator (`src/margin_engine/evaluator.py` & `src/margin_engine/__init__.py`)

- [x] 2.1 Define `BPS_DENOMINATOR: int = 10_000` and the `ASSET_CLASS_BPS: dict[AssetClass, int]` lookup table (`CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, `CRYPTO: 4_000`) in `src/margin_engine/evaluator.py` without `if/elif` chains (REQ-11).
- [x] 2.2 Implement a private `_validate_strict_int(name: str, value: object, *, min_value: int, max_value: int | None = None) -> int` helper in `src/margin_engine/evaluator.py` that rejects `bool` and non-`int` values, enforces range bounds, and raises descriptive `ValueError` exceptions (REQ-07, REQ-08, REQ-10).
- [x] 2.3 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating `1 <= maintenance_bps <= 10_000` and `0 <= warning_buffer_bps <= 10_000` with default `warning_buffer_bps = 0` (REQ-07, REQ-08, REQ-09).
- [x] 2.4 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py` using exact integer arithmetic (`// 10_000`, no `float`) to validate `loan_cents >= 0`, sum per-position weighted collateral via `ASSET_CLASS_BPS` (raising `ValueError` on unsupported asset classes), compute `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents`, and classify `MarginStatus` (`LIQUIDATE`, `WARNING`, `HEALTHY`) (REQ-10 through REQ-18).
- [x] 2.5 Create `src/margin_engine/__init__.py` re-exporting `AssetClass`, `CollateralPosition`, `MarginSnapshot`, `MarginStatus`, `ASSET_CLASS_BPS`, and `MarginPolicyEvaluator`.

## Phase 3: Unit Testing & Verification (`tests/test_margin_engine.py`)

- [x] 3.1 Create `tests/test_margin_engine.py` with contract and schema tests verifying exact `AssetClass` and `MarginStatus` members, `CollateralPosition` acceptance of `market_value_cents >= 0` and rejection of `< 0`, invalid enum values, unexpected extra fields (`extra="forbid"`), and immutability (`frozen=True`) for both `CollateralPosition` and `MarginSnapshot`.
- [x] 3.2 Add policy configuration and input validation tests in `tests/test_margin_engine.py` verifying `ValueError` on invalid `maintenance_bps` (`0`, `-1`, `10_001`, `True`, `False`, `8000.0`, `"8000"`), invalid `warning_buffer_bps` (`-1`, `10_001`, `True`, `False`, `500.0`), invalid `loan_cents` (`-1`, `True`, `False`, `100.0`), and valid boundary values (`maintenance_bps` in `{1, 10_000}`, default `warning_buffer_bps = 0`, and `warning_buffer_bps = 10_000`).
- [x] 3.3 Add evaluation and boundary tests in `tests/test_margin_engine.py` covering all five `AssetClass` weights, healthy/warning/liquidate multi-asset scenarios from `spec.md`, exact boundary equalities (`effective == required`, `effective == warn`, and `warning_buffer_bps == 0`), empty portfolios with `loan_cents == 0` vs `loan_cents > 0`, per-position integer floor division (two 1-cent `TREASURY` positions summing to `0`), and large integer cent amounts exceeding `2**53` without floating-point drift.
- [x] 3.4 Execute `pytest` on `tests/test_margin_engine.py`, verify all tests pass with zero errors, and update all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.
