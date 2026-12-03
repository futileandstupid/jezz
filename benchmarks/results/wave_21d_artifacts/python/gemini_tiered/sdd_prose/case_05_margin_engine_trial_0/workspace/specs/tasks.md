# Tasks: Margin Policy Evaluator (`margin_engine`)

## Phase 1: Domain Contracts & Package Structure

- [x] 1.1 Create `src/margin_engine/contracts.py` defining `BPS_DENOMINATOR: Final[int] = 10_000`, `AssetClass(StrEnum)` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`), and `MarginStatus(StrEnum)` (`HEALTHY`, `WARNING`, `LIQUIDATE`).
- [x] 1.2 Define the immutable `ASSET_CLASS_WEIGHT_BPS: Final[Mapping[AssetClass, int]]` lookup table wrapped in `MappingProxyType` mapping `CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, and `CRYPTO: 4_000` in `src/margin_engine/contracts.py`.
- [x] 1.3 Define frozen Pydantic v2 models `CollateralPosition` (`symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot` (`effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`) with `ConfigDict(extra="forbid", frozen=True)` in `src/margin_engine/contracts.py`.
- [x] 1.4 Create `src/margin_engine/__init__.py` re-exporting `AssetClass`, `MarginStatus`, `CollateralPosition`, `MarginSnapshot`, and `MarginPolicyEvaluator` via `__all__`.

## Phase 2: Margin Policy Evaluator

- [x] 2.1 Create `src/margin_engine/evaluator.py` with the internal `_validate_int_range(value: int, *, name: str, min_value: int, max_value: int | None = None) -> int` helper that rejects booleans, non-integers, and out-of-range values with descriptive `ValueError` exceptions.
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` validating `maintenance_bps` in `[1, 10_000]` and `warning_buffer_bps` in `[0, 10_000]`.
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` validating `loan_cents >= 0`, computing per-position floor-divided `effective_collateral_cents` via `ASSET_CLASS_WEIGHT_BPS`, computing `required_margin_cents`, `warning_margin_cents`, and `shortfall_cents` with exact integer arithmetic (`// 10_000`), classifying `MarginStatus` (`LIQUIDATE`, `WARNING`, `HEALTHY`), and returning an immutable `MarginSnapshot`.

## Phase 3: Unit Testing (`tests/test_margin_engine.py`)

- [x] 3.1 Create `tests/test_margin_engine.py` with tests verifying all five `AssetClass` basis-point weights in a multi-asset `HEALTHY` portfolio and confirming exact integer arithmetic without `float` precision loss on large cent amounts.
- [x] 3.2 Add tests for `MarginStatus` classification boundaries: `HEALTHY` above and exactly at `warning_margin_cents`, `WARNING` strictly between thresholds and exactly at `required_margin_cents` when `warning_buffer_bps > 0`, `LIQUIDATE` below `required_margin_cents` with positive `shortfall_cents`, and zero `warning_buffer_bps` (default and explicit `0`) collapsing the `WARNING` band.
- [x] 3.3 Add edge-case tests for per-position integer floor truncation (e.g., two `TREASURY` positions of `1` cent yielding `0`), empty `positions=()` with `loan_cents=0` (`HEALTHY`), and empty `positions=()` with `loan_cents > 0` (`LIQUIDATE`).
- [x] 3.4 Add negative validation tests verifying `ValueError` on invalid `maintenance_bps` (`0`, `-1`, `10_001`, `True`, `False`), invalid `warning_buffer_bps` (`-1`, `10_001`, `True`, `False`), and invalid `loan_cents` (`-1`, `-100`, `True`, `False`).
- [x] 3.5 Add Pydantic schema containment tests verifying `ValidationError` on negative `market_value_cents`, unexpected extra fields on `CollateralPosition` and `MarginSnapshot`, invalid enum values, and post-initialization attribute mutation.

## Phase 4: Verification

- [x] 4.1 Run `pytest` on `tests/test_margin_engine.py` and confirm all unit tests pass with zero warnings or errors.
- [x] 4.2 Verify full compliance with `spec.md`, `design.md`, and the Project Engineering Constitution (exact signatures, Python 3.14 type annotations, no `float` arithmetic, lookup-table weights, and all checklist items toggled to `- [x]`).
