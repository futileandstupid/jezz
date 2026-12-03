# Implementation Tasks: Margin Policy Evaluation Engine (`margin_engine`)

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/margin_engine/__init__.py` as the package marker (with clean public re-exports of contracts and evaluator if appropriate).
- [x] 1.2 Implement `AssetClass` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) and `MarginStatus` (`HEALTHY`, `WARNING`, `LIQUIDATE`) as `enum.StrEnum` subclasses in `src/margin_engine/contracts.py` (REQ-01, REQ-02).
- [x] 1.3 Implement `CollateralPosition` (`symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot` (`effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`) as Pydantic `BaseModel` classes with `model_config = ConfigDict(extra="forbid")` in `src/margin_engine/contracts.py` (REQ-03, REQ-04).

## Phase 2: Margin Policy Evaluator

- [x] 2.1 Define `BPS_DENOMINATOR: int = 10_000` and the `COLLATERAL_WEIGHT_BPS: dict[AssetClass, int]` lookup table mapping `CASH -> 10_000`, `TREASURY -> 9_500`, `CORP_BOND -> 8_000`, `EQUITY -> 7_000`, and `CRYPTO -> 4_000` in `src/margin_engine/evaluator.py` (REQ-07).
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating that `maintenance_bps` is an `int` (not `bool`) in `1..10_000` and `warning_buffer_bps` is an `int` (not `bool`) in `0..10_000`, raising descriptive `ValueError` exceptions otherwise (REQ-05, REQ-06).
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py`:
  - Validate `loan_cents` is a non-negative `int` (not `bool`), raising a descriptive `ValueError` if invalid (REQ-08).
  - Compute `effective_collateral_cents = sum((p.market_value_cents * COLLATERAL_WEIGHT_BPS[p.asset_class]) // 10_000 for p in positions)` using exact integer arithmetic (REQ-09).
  - Compute `required_margin_cents = (loan_cents * self._maintenance_bps) // 10_000` and `warning_threshold_cents = (loan_cents * (self._maintenance_bps + self._warning_buffer_bps)) // 10_000` using exact integer arithmetic (REQ-10).
  - Compute `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)` (REQ-11).
  - Classify `status` as `MarginStatus.LIQUIDATE`, `MarginStatus.WARNING`, or `MarginStatus.HEALTHY` and return `MarginSnapshot` (REQ-12, REQ-13, REQ-14).

## Phase 3: Unit Testing (`tests/test_margin_engine.py`)

- [x] 3.1 Write contract validation tests in `tests/test_margin_engine.py` covering `AssetClass` and `MarginStatus` members/values, valid `CollateralPosition` and `MarginSnapshot` construction and JSON round-tripping, and `pydantic.ValidationError` on negative `market_value_cents`, invalid `asset_class`, and unexpected extra JSON fields (REQ-01..04, REQ-15).
- [x] 3.2 Write policy configuration and lookup-table tests in `tests/test_margin_engine.py` verifying all `COLLATERAL_WEIGHT_BPS` entries, valid boundary initialization (`maintenance_bps` at `1` and `10_000`; `warning_buffer_bps` at `0` and `10_000`), and `ValueError` on out-of-range values (`0`, `-1`, `10_001`) or boolean arguments (REQ-05..07, REQ-15).
- [x] 3.3 Write valuation, precision, boundary, and edge-case tests in `tests/test_margin_engine.py` covering:
  - Individual weighting for each `AssetClass` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`).
  - Multi-asset `HEALTHY`, `WARNING`, and `LIQUIDATE` acceptance scenarios from `spec.md`.
  - Exact integer floor-division precision (`market_value_cents=10_001`, `CORP_BOND`, `maintenance_bps=3_333`, `loan_cents=10_001`) without floating-point drift.
  - Exact boundary conditions (`effective == required - 1`, `effective == required` with `warning_buffer_bps > 0` and `warning_buffer_bps == 0`, `effective == warning_threshold`).
  - Empty portfolio with zero loan (`HEALTHY`) and positive loan (`LIQUIDATE`), plus `ValueError` for negative `loan_cents` or boolean `loan_cents` (REQ-08..15).

## Phase 4: Verification & Compliance

- [x] 4.1 Execute `pytest` on `tests/test_margin_engine.py` and verify all test cases pass cleanly.
- [x] 4.2 Audit `src/margin_engine/contracts.py`, `src/margin_engine/evaluator.py`, and `tests/test_margin_engine.py` for full compliance with `spec.md`, `design.md`, and the Project Engineering Constitution (Python 3.14 type annotations, zero `float` arithmetic, table-driven asset-class weights, strict input validation, and no swallowed exceptions).
