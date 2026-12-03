# Implementation Tasks: Margin Policy Engine (`margin_engine`)

## Phase 1: Package Structure & Domain Contracts

- [x] 1.1 Create `src/margin_engine/contracts.py` and define `AssetClass(StrEnum)` (`CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, `CRYPTO = "crypto"`) and `MarginStatus(StrEnum)` (`HEALTHY = "healthy"`, `WARNING = "warning"`, `LIQUIDATE = "liquidate"`) (REQ-001, REQ-002).
- [x] 1.2 Define `BPS_DENOMINATOR: Final[int] = 10_000` and the `COLLATERAL_WEIGHT_BPS: Final[dict[AssetClass, int]]` lookup table in `src/margin_engine/contracts.py` mapping all five `AssetClass` members to their exact basis-point weights (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`) (REQ-010).
- [x] 1.3 Define `CollateralPosition(BaseModel)` (with `symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot(BaseModel)` (with `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`) in `src/margin_engine/contracts.py`, both configured with `model_config = ConfigDict(extra="forbid")` (REQ-003, REQ-004, REQ-005).

## Phase 2: Margin Policy Evaluator & Package Exports

- [x] 2.1 Implement the private module-level helper `_validate_int_bounds(value: int, *, name: str, min_value: int, max_value: int | None = None) -> int` in `src/margin_engine/evaluator.py`, explicitly rejecting `bool` and non-`int` values and raising descriptive `ValueError` exceptions when bounds are violated (REQ-006, REQ-007, REQ-009).
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating `maintenance_bps` in `1..10_000` and `warning_buffer_bps` in `0..10_000` (REQ-006, REQ-007, REQ-008).
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py` using exact integer arithmetic (`// BPS_DENOMINATOR`), `COLLATERAL_WEIGHT_BPS` lookups, per-position floor truncation, exact `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents` computation, and `MarginStatus` classification (`LIQUIDATE`, `WARNING`, `HEALTHY`) with zero floating-point operations (REQ-009 through REQ-016).
- [x] 2.4 Create `src/margin_engine/__init__.py` exporting the public symbols (`AssetClass`, `BPS_DENOMINATOR`, `COLLATERAL_WEIGHT_BPS`, `CollateralPosition`, `MarginPolicyEvaluator`, `MarginSnapshot`, `MarginStatus`).

## Phase 3: Unit & Boundary Tests (`tests/test_margin_engine.py`)

- [x] 3.1 Add contract validation tests in `tests/test_margin_engine.py` covering `AssetClass` and `MarginStatus` members/values, `COLLATERAL_WEIGHT_BPS` entries, valid `CollateralPosition` (including `market_value_cents == 0`) and `MarginSnapshot` construction, and `pydantic.ValidationError` on negative `market_value_cents`, invalid enum values, malformed types, and unexpected extra fields (REQ-001 through REQ-005).
- [x] 3.2 Add parametrized policy initialization and `loan_cents` validation tests in `tests/test_margin_engine.py` verifying inclusive boundary acceptance (`maintenance_bps` in `1..10_000`, `warning_buffer_bps` in `0..10_000`, `loan_cents >= 0`), default `warning_buffer_bps=0`, and descriptive `ValueError` on out-of-range values (`0`, `-1`, `10_001`) and non-integer/boolean inputs (`True`, `False`, `float`, `str`) (REQ-006 through REQ-009).
- [x] 3.3 Add acceptance scenario tests in `tests/test_margin_engine.py` covering all scenarios from `spec.md` Section 5: healthy mixed-asset portfolio, warning band, liquidation with exact shortfall, exact boundary equality at required and warning thresholds, zero warning buffer eliminating the warning band, empty positions with zero loan, and per-position integer floor truncation (REQ-010 through REQ-015).
- [x] 3.4 Add edge-case and exact integer precision tests in `tests/test_margin_engine.py` covering each of the five `AssetClass` weights individually, combined basis points exceeding `10_000` (e.g., `maintenance_bps=10_000, warning_buffer_bps=10_000`), large monetary values exceeding IEEE-754 float53 precision (e.g., `10**18 + 1` cents), and strict `type(...) is int` assertions on all numeric fields of `MarginSnapshot` (REQ-010, REQ-011, REQ-016).

## Phase 4: Verification & Completion

- [x] 4.1 Run `pytest` on `tests/test_margin_engine.py`, confirm all tests pass and no floating-point arithmetic exists in `src/margin_engine/`, and update all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.
