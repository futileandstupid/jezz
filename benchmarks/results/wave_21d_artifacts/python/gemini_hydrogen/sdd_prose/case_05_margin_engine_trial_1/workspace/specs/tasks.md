# tasks.md
# Margin Engine Implementation Tasks

## 1. Package & Data Contracts

- [x] 1.1 Create `src/margin_engine/__init__.py` to initialize the `margin_engine` package.
- [x] 1.2 Implement `AssetClass` (`StrEnum`: `CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) and `MarginStatus` (`StrEnum`: `HEALTHY`, `WARNING`, `LIQUIDATE`) in `src/margin_engine/contracts.py`.
- [x] 1.3 Implement `CollateralPosition` (`BaseModel` with `ConfigDict(extra="forbid")`, `symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot` (`BaseModel` with `ConfigDict(extra="forbid")`, `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`) in `src/margin_engine/contracts.py`.

## 2. Margin Policy Evaluator

- [x] 2.1 Define `BPS_DENOMINATOR: Final[int] = 10_000` and `ASSET_CLASS_WEIGHT_BPS: Final[dict[AssetClass, int]]` lookup table (`CASH`: `10_000`, `TREASURY`: `9_500`, `CORP_BOND`: `8_000`, `EQUITY`: `7_000`, `CRYPTO`: `4_000`) in `src/margin_engine/evaluator.py`.
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` with `ValueError` validation ensuring `maintenance_bps` is in `1..10_000` and `warning_buffer_bps` is in `0..10_000`.
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` with `loan_cents < 0` `ValueError` validation, exact integer floor-division arithmetic for `effective_collateral_cents`, `required_margin_cents`, `warn_cents`, and `shortfall_cents`, and status classification (`LIQUIDATE`, `WARNING`, `HEALTHY`).

## 3. Unit Tests & Verification

- [x] 3.1 Create `tests/test_margin_engine.py` with tests covering all acceptance scenarios (healthy mixed collateral, warning zone crypto, liquidation corp bond, zero boundary with empty positions and zero loan).
- [x] 3.2 Add unit tests in `tests/test_margin_engine.py` verifying all 5 `AssetClass` haircut weights, per-position integer floor truncation on odd cent values, and exact boundary equality (`effective_collateral_cents == required_margin_cents` and `effective_collateral_cents == warn_cents`).
- [x] 3.3 Add unit tests in `tests/test_margin_engine.py` verifying validation errors: `pydantic.ValidationError` for negative `market_value_cents`, unknown `asset_class`, and extra fields on `CollateralPosition` and `MarginSnapshot`, plus `ValueError` for out-of-range `maintenance_bps` / `warning_buffer_bps` and negative `loan_cents`.
- [x] 3.4 Run `pytest` on `tests/test_margin_engine.py` and verify all tests pass with zero failures.
