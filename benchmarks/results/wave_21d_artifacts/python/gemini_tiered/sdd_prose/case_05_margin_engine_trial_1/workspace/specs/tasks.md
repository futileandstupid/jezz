# Tasks: Margin Policy Evaluation Engine (`margin_engine`)

## 1. Package Setup & Data Contracts (`src/margin_engine/contracts.py`)

- [x] 1.1 Create `src/margin_engine/__init__.py` exporting `AssetClass`, `CollateralPosition`, `MarginPolicyEvaluator`, `MarginSnapshot`, and `MarginStatus`.
- [x] 1.2 Define `AssetClass(StrEnum)` (`CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, `CRYPTO = "crypto"`) and `MarginStatus(StrEnum)` (`HEALTHY = "healthy"`, `WARNING = "warning"`, `LIQUIDATE = "liquidate"`) in `src/margin_engine/contracts.py` (REQ-01, REQ-02).
- [x] 1.3 Define `CollateralPosition(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int = Field(ge=0)` in `src/margin_engine/contracts.py` (REQ-03, REQ-04, REQ-05).
- [x] 1.4 Define `MarginSnapshot(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus` in `src/margin_engine/contracts.py` (REQ-04, REQ-06).

## 2. Margin Policy Evaluator (`src/margin_engine/evaluator.py`)

- [x] 2.1 Define module constants (`BPS_DENOMINATOR = 10_000`, `MIN_MAINTENANCE_BPS = 1`, `MIN_WARNING_BUFFER_BPS = 0`, `MAX_BPS = 10_000`) and immutable `ASSET_CLASS_ADVANCE_RATES_BPS: Final[Mapping[AssetClass, int]]` via `MappingProxyType` mapping all five `AssetClass` members to exact integer basis-point advance rates in `src/margin_engine/evaluator.py` (REQ-09, REQ-18).
- [x] 2.2 Implement `_validate_int_in_range` helper in `src/margin_engine/evaluator.py` that rejects `bool` and non-`int` values as well as out-of-range integers with descriptive `ValueError` messages (REQ-07, REQ-08, REQ-10).
- [x] 2.3 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` validating `maintenance_bps` in `[1, 10_000]` and `warning_buffer_bps` in `[0, 10_000]` while permitting `maintenance_bps + warning_buffer_bps > 10_000` (REQ-07, REQ-08).
- [x] 2.4 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` using exclusively integer arithmetic (`// 10_000`) to validate `loan_cents >= 0`, compute per-position floored `effective_collateral_cents`, `required_margin_cents`, `warning_threshold_cents`, `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`, and classify `MarginStatus` (`LIQUIDATE`, `WARNING`, `HEALTHY`) (REQ-09..REQ-18).

## 3. Unit Tests & Verification (`tests/test_margin_engine.py`)

- [x] 3.1 Add contract unit tests in `tests/test_margin_engine.py` covering `AssetClass` and `MarginStatus` enum values, `CollateralPosition` non-negative `market_value_cents` enforcement, and `extra="forbid"` rejection on both `CollateralPosition` and `MarginSnapshot` (REQ-01..REQ-06).
- [x] 3.2 Add policy configuration tests in `tests/test_margin_engine.py` covering valid boundary values (`maintenance_bps` at `1` and `10_000`, `warning_buffer_bps` at `0` and `10_000`, combined sum `> 10_000`) and `ValueError` rejections for out-of-range and `bool` values (`0`, `-1`, `10_001`, `True`, `False`) (REQ-07, REQ-08).
- [x] 3.3 Add evaluation scenario tests in `tests/test_margin_engine.py` covering all five asset classes combined (`HEALTHY`), `WARNING` band with zero shortfall, `LIQUIDATE` with positive shortfall, empty positions with `loan_cents == 0`, and combined `maintenance_bps + warning_buffer_bps > 10_000` (REQ-09..REQ-17).
- [x] 3.4 Add boundary, truncation, and error-path tests in `tests/test_margin_engine.py` covering exact `eff == req` (with zero and positive `warning_buffer_bps`), `eff == warn`, `eff == req - 1`, per-position floor truncation (`1`-cent `TREASURY` positions), invalid `loan_cents` (`-1`, `True`, `False`), and large integer precision beyond 53-bit float limits (REQ-10..REQ-18).
- [x] 3.5 Run `pytest` against `tests/test_margin_engine.py`, verify all tests pass with zero warnings/errors, and mark all tasks complete.
