# Margin Engine Implementation Tasks (`tasks.md`)

## Phase 1: Package & Data Contracts

- [x] 1.1 Create `src/margin_engine/__init__.py` as the package marker.
- [x] 1.2 Implement `AssetClass` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) and `MarginStatus` (`HEALTHY`, `WARNING`, `LIQUIDATE`) `StrEnum` definitions in `src/margin_engine/contracts.py` (`REQ-001`, `REQ-007`).
- [x] 1.3 Implement `CollateralPosition` (`symbol`, `asset_class`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot` (`effective_collateral_cents`, `required_margin_cents`, `shortfall_cents`, `status`) in `src/margin_engine/contracts.py` using `ConfigDict(extra="forbid")` (`REQ-002`).

## Phase 2: Margin Policy Evaluator

- [x] 2.1 Define `BPS_DENOMINATOR: Final[int] = 10_000` and the `ASSET_CLASS_WEIGHT_BPS: Final[dict[AssetClass, int]]` lookup table in `src/margin_engine/evaluator.py` mapping each `AssetClass` to its exact integer basis-point weight (`REQ-001`).
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` in `src/margin_engine/evaluator.py`, validating `1 <= maintenance_bps <= 10_000` and `0 <= warning_buffer_bps <= 10_000` and raising descriptive `ValueError` exceptions on out-of-range inputs (`REQ-003`).
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py`, validating `loan_cents >= 0` (`REQ-004`), computing exact integer effective collateral via floor division (`REQ-005`), calculating `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents` (`REQ-006`), and classifying status as `LIQUIDATE`, `WARNING`, or `HEALTHY` (`REQ-007`).

## Phase 3: Unit Tests & Verification

- [x] 3.1 Add `pytest` unit tests in `tests/test_margin_engine.py` verifying exact haircut weights for all `AssetClass` members (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`) and exact integer floor division on odd cent amounts (`REQ-001`, `REQ-005`).
- [x] 3.2 Add `pytest` unit tests in `tests/test_margin_engine.py` covering all acceptance scenarios: healthy multi-asset portfolio, warning band (`req <= eff < warn`), liquidation shortfall (`eff < req`), and boundary equality (`positions=()`, `loan_cents=0`, `warning_buffer_bps=0`) (`REQ-005`, `REQ-006`, `REQ-007`).
- [x] 3.3 Add `pytest` unit tests in `tests/test_margin_engine.py` covering boundary values and error paths: `maintenance_bps` (`0`, `-1`, `10_001` vs `1`, `10_000`), `warning_buffer_bps` (`-1`, `10_001` vs `0`, `10_000`), `loan_cents = -1` raising `ValueError`, and `CollateralPosition` / `MarginSnapshot` raising `pydantic.ValidationError` on negative `market_value_cents` or unexpected extra fields (`REQ-002`, `REQ-003`, `REQ-004`).
- [x] 3.4 Run `pytest tests/test_margin_engine.py` and confirm all unit tests pass without skipped or relaxed assertions.
