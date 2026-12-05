# tasks.md
# Margin Engine Implementation & Verification Tasks

## 1. Package & Data Contracts (`src/margin_engine/`)

- [x] 1.1 Create `src/margin_engine/__init__.py` to initialize the `margin_engine` package.
- [x] 1.2 Implement `AssetClass(StrEnum)` and `MarginStatus(StrEnum)` in `src/margin_engine/contracts.py` with exact member names and string values (`CASH="cash"`, `TREASURY="treasury"`, `CORP_BOND="corp_bond"`, `EQUITY="equity"`, `CRYPTO="crypto"`; `HEALTHY="healthy"`, `WARNING="warning"`, `LIQUIDATE="liquidate"`).
- [x] 1.3 Implement `CollateralPosition(BaseModel)` and `MarginSnapshot(BaseModel)` in `src/margin_engine/contracts.py` with `model_config = ConfigDict(extra="forbid")`, `market_value_cents: int = Field(ge=0)`, and exact field names and type annotations.

## 2. Margin Policy Evaluator (`src/margin_engine/evaluator.py`)

- [x] 2.1 Define `ASSET_WEIGHT_BPS: dict[AssetClass, int]` lookup table in `src/margin_engine/evaluator.py` mapping `AssetClass` members to exact integer basis-point weights (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`).
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` with descriptive `ValueError` checks enforcing `1 <= maintenance_bps <= 10_000` and `0 <= warning_buffer_bps <= 10_000`.
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` with `loan_cents < 0` `ValueError` validation, per-position exact integer floor weighting `(p.market_value_cents * bps) // 10_000`, exact integer `required_margin_cents` and `warn` threshold calculations, `shortfall_cents = max(0, required_margin_cents - effective_collateral_cents)`, and `MarginStatus` classification (`LIQUIDATE`, `WARNING`, `HEALTHY`) without any `float` arithmetic.

## 3. Unit Tests & Verification (`tests/test_margin_engine.py`)

- [x] 3.1 Add `pytest` tests in `tests/test_margin_engine.py` covering all five `AssetClass` basis-point weights and per-position integer floor truncation on mixed-asset portfolios.
- [x] 3.2 Add `pytest` tests covering `HEALTHY`, `WARNING`, and `LIQUIDATE` status bands, exact boundary conditions (`effective_collateral_cents == warn`, `effective_collateral_cents == required_margin_cents`, `warning_buffer_bps == 0`), and `shortfall_cents` computation.
- [x] 3.3 Add `pytest` tests for edge cases: empty `positions = ()` with `loan_cents = 0` and `loan_cents > 0`, as well as zero-value positions (`market_value_cents = 0`).
- [x] 3.4 Add `pytest` tests for input and parameter validation: invalid `maintenance_bps` (`0`, `-1`, `10_001`) and `warning_buffer_bps` (`-1`, `10_001`) raising `ValueError`, valid boundary bps values (`1`, `10_000`, `0`), negative `loan_cents` raising `ValueError`, negative `market_value_cents` raising `ValidationError`, and extra fields on `CollateralPosition` and `MarginSnapshot` raising `ValidationError`.
- [x] 3.5 Execute `pytest tests/test_margin_engine.py` and confirm all unit tests pass.
