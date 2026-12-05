# tasks.md
# Tasks: Margin Engine

## Phase 1: Data Contracts & Lookup Table (`src/margin_engine/contracts.py`)

- [ ] 1.1 Implement `AssetClass` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) and `MarginStatus` (`HEALTHY`, `WARNING`, `LIQUIDATE`) as `enum.StrEnum` classes in `src/margin_engine/contracts.py`.
- [ ] 1.2 Define `BPS_DENOMINATOR: int = 10_000` and the immutable `ASSET_CLASS_WEIGHT_BPS: MappingProxyType[AssetClass, int]` lookup table mapping each `AssetClass` to its exact basis-point weight (`10_000`, `9_500`, `8_000`, `7_000`, `4_000`) in `src/margin_engine/contracts.py` (`REQ-03`).
- [ ] 1.3 Implement `CollateralPosition` (`symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot` (`effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`) with `ConfigDict(extra="forbid")` in `src/margin_engine/contracts.py` (`REQ-01`, `REQ-02`).

## Phase 2: Margin Policy Evaluator (`src/margin_engine/evaluator.py`)

- [ ] 2.1 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating `1 <= maintenance_bps <= 10_000` and `0 <= warning_buffer_bps <= 10_000` and raising descriptive `ValueError` exceptions on out-of-range inputs (`REQ-04`, `REQ-05`).
- [ ] 2.2 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py` with:
  - `loan_cents < 0` guard raising a descriptive `ValueError` (`REQ-06`).
  - Per-position exact integer floor-division sum `sum((p.market_value_cents * ASSET_CLASS_WEIGHT_BPS[p.asset_class]) // BPS_DENOMINATOR for p in positions)` (`REQ-07`).
  - Exact integer thresholds `req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR` and `warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR` (`REQ-08`).
  - Shortfall `max(0, req - eff)` (`REQ-09`) and `LIQUIDATE` / `WARNING` / `HEALTHY` status classification (`REQ-10`, `REQ-11`, `REQ-12`).

## Phase 3: Unit Tests & Verification (`tests/test_margin_engine.py`)

- [ ] 3.1 Add `pytest` unit tests in `tests/test_margin_engine.py` verifying `CollateralPosition` and `MarginSnapshot` validation (`ge=0` rejection of negative `market_value_cents`, `extra="forbid"` rejection of unexpected fields, zero-value acceptance) and `ASSET_CLASS_WEIGHT_BPS` weights (`REQ-01`, `REQ-02`, `REQ-03`).
- [ ] 3.2 Add `pytest` unit tests in `tests/test_margin_engine.py` verifying `MarginPolicyEvaluator` bounds validation (`maintenance_bps` at `0`, `-1`, `10_001` vs valid `1`, `10_000`; `warning_buffer_bps` at `-1`, `10_001` vs valid `0`, `10_000`) and `evaluate` rejection of `loan_cents < 0` (`REQ-04`, `REQ-05`, `REQ-06`).
- [ ] 3.3 Add `pytest` unit tests in `tests/test_margin_engine.py` covering all acceptance scenarios: `HEALTHY`, `WARNING`, `LIQUIDATE` with positive `shortfall_cents`, `warning_buffer_bps == 0` boundary equality (`eff == req` -> `HEALTHY`), mixed asset classes with odd-cent per-position floor truncation, and empty `positions = ()` with `loan_cents = 0` (`REQ-07`–`REQ-12`).
- [ ] 3.4 Run `pytest tests/test_margin_engine.py` and confirm all unit tests pass without skipped or relaxed assertions.
