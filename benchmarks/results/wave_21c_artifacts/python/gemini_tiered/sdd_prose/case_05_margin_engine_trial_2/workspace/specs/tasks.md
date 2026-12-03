# Implementation Tasks: Margin Policy Engine (`margin_engine`)

## Phase 1: Domain Contracts (`src/margin_engine/contracts.py`)

- [x] 1.1 Create `src/margin_engine/contracts.py` and define `AssetClass(StrEnum)` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) and `MarginStatus(StrEnum)` (`HEALTHY`, `WARNING`, `LIQUIDATE`) matching `spec.md` (`REQ-01`, `REQ-02`).
- [x] 1.2 Define `CollateralPosition(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int = Field(ge=0)` (`REQ-03`, `REQ-04`).
- [x] 1.3 Define `MarginSnapshot(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus` (`REQ-05`).
- [x] 1.4 Create `src/margin_engine/__init__.py` re-exporting public contracts and evaluator symbols.

## Phase 2: Policy Evaluator (`src/margin_engine/evaluator.py`)

- [x] 2.1 Create `src/margin_engine/evaluator.py` defining `BPS_DENOMINATOR: int = 10_000` and the `ASSET_CLASS_WEIGHT_BPS: dict[AssetClass, int]` lookup table mapping each `AssetClass` to its exact basis-point weight (`REQ-06`).
- [x] 2.2 Implement module-level `_validate_int_range(...)` helper rejecting `bool`, non-`int`, and out-of-range integer values with descriptive `ValueError` messages (`REQ-07`, `REQ-08`, `REQ-10`).
- [x] 2.3 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` validating `maintenance_bps` in `[1, 10_000]` and `warning_buffer_bps` in `[0, 10_000]` (`REQ-07`, `REQ-08`, `REQ-09`).
- [x] 2.4 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` validating `loan_cents >= 0`, computing per-position exact integer floor-division effective collateral, required margin, warning threshold, shortfall (`max(0, req - eff)`), and `MarginStatus` classification (`LIQUIDATE`, `WARNING`, `HEALTHY`) without floating-point arithmetic (`REQ-10`–`REQ-16`).

## Phase 3: Verification & Unit Testing (`tests/test_margin_engine.py`)

- [x] 3.1 Create `tests/test_margin_engine.py` with unit tests for `AssetClass`, `MarginStatus`, `CollateralPosition` (valid values including `0`, negative `market_value_cents`, invalid `asset_class`, unexpected extra fields), and `MarginSnapshot` (unexpected extra fields) (`REQ-01`–`REQ-05`, `REQ-17`).
- [x] 3.2 Add parameterized unit tests verifying exact basis-point haircut weights for all five `AssetClass` members (`REQ-06`, `REQ-11`, `REQ-17`).
- [x] 3.3 Add unit tests covering all acceptance scenarios: healthy multi-asset portfolio, warning zone, liquidation zone with positive shortfall, per-position integer floor truncation (e.g., two 1-cent Treasury positions), exact boundary equalities (`eff == req`, `eff == warn`, default `warning_buffer_bps == 0`), empty portfolio with zero vs positive loan, and large arbitrary-precision integer values (`REQ-09`, `REQ-11`–`REQ-17`).
- [x] 3.4 Add unit tests verifying `ValueError` rejection for invalid `maintenance_bps` (`0`, `-1`, `10_001`, `bool`, `float`, `str`), `warning_buffer_bps` (`-1`, `10_001`, `bool`, `float`), and `loan_cents` (`-1`, `bool`, `float`) (`REQ-07`, `REQ-08`, `REQ-10`, `REQ-17`).
- [x] 3.5 Execute `pytest` to confirm all tests pass cleanly and mark all checklist items in `tasks.md` complete (`- [x]`).