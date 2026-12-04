# Implementation Tasks: Margin Policy Engine (`margin_engine`)

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create the `src/margin_engine/` package and `src/margin_engine/__init__.py` exporting the public API (`AssetClass`, `MarginStatus`, `CollateralPosition`, `MarginSnapshot`, `MarginPolicyEvaluator`).
- [x] 1.2 Implement `AssetClass(StrEnum)` (`CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, `CRYPTO = "crypto"`) and `MarginStatus(StrEnum)` (`HEALTHY = "healthy"`, `WARNING = "warning"`, `LIQUIDATE = "liquidate"`) in `src/margin_engine/contracts.py` (REQ-01, REQ-02).
- [x] 1.3 Implement `CollateralPosition(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `symbol: str`, `asset_class: AssetClass`, and `market_value_cents: int = Field(ge=0)` in `src/margin_engine/contracts.py` (REQ-03, REQ-04).
- [x] 1.4 Implement `MarginSnapshot(BaseModel)` with `model_config = ConfigDict(extra="forbid")`, `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, and `status: MarginStatus` in `src/margin_engine/contracts.py` (REQ-05, REQ-06).

## Phase 2: Margin Policy Evaluator

- [x] 2.1 Define basis-point constants (`BPS_DENOMINATOR = 10_000`, `MIN_MAINTENANCE_BPS = 1`, `MAX_BPS = 10_000`, `MIN_WARNING_BUFFER_BPS = 0`) and the immutable `ASSET_CLASS_WEIGHT_BPS: Final[MappingProxyType[AssetClass, int]]` lookup table (`CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, `CRYPTO: 4_000`) in `src/margin_engine/evaluator.py` (REQ-11, Article VI).
- [x] 2.2 Implement strict integer validation (`_is_strict_int`, explicitly rejecting `bool` and non-`int` types) and `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` raising descriptive `ValueError` for `maintenance_bps` outside `1..10_000` or `warning_buffer_bps` outside `0..10_000` in `src/margin_engine/evaluator.py` (REQ-07, REQ-08, REQ-09).
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py` using pure integer arithmetic (`// 10_000`, zero `float` usage): validate `loan_cents >= 0` as strict `int`, sum per-position floor-truncated effective collateral via `ASSET_CLASS_WEIGHT_BPS`, compute `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents`, and classify `MarginStatus` (`LIQUIDATE` / `WARNING` / `HEALTHY`) (REQ-10..REQ-17, Article III, Article V).

## Phase 3: Unit & Acceptance Testing

- [x] 3.1 Add contract unit tests in `tests/test_margin_engine.py` verifying `AssetClass` and `MarginStatus` members/values, valid `CollateralPosition` (including `market_value_cents=0`) and `MarginSnapshot` construction, and `ValueError`/`ValidationError` on negative `market_value_cents`, invalid `asset_class`, and unexpected extra fields on both models (REQ-01..REQ-06).
- [x] 3.2 Add policy initialization tests in `tests/test_margin_engine.py` covering default `warning_buffer_bps=0`, inclusive bounds (`maintenance_bps` in `{1, 10_000}`, `warning_buffer_bps` in `{0, 10_000}`), out-of-range values (`0`, `-1`, `10_001`), and non-strict integers (`True`, `False`, `5000.0`, `"5000"`) raising `ValueError` (REQ-07..REQ-09).
- [x] 3.3 Add evaluation acceptance and edge-case tests in `tests/test_margin_engine.py` covering the mixed 5-asset-class `HEALTHY` portfolio, `WARNING` band, `LIQUIDATE` with exact shortfall, exact boundary equality (`eff == req < warn`, `eff == warn`, `eff == req - 1`), default `warning_buffer_bps=0` collapsing the `WARNING` band, per-position floor truncation (`2 x TREASURY @ 1 cent` yielding `effective_collateral_cents == 0`), empty `positions` with zero and positive `loan_cents`, invalid `loan_cents` (`-1`, `True`, `False`, `100.0`), and large monetary values (`10**18` cents) without precision drift (REQ-10..REQ-17).

## Phase 4: Verification & Governance Sign-Off

- [x] 4.1 Run `pytest` against `tests/test_margin_engine.py`, confirm all tests pass, verify Python 3.14 type annotations and absence of `float` arithmetic across `src/margin_engine/`, and mark all checklist items complete (Article II, Article III, Article VII).
