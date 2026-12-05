# Margin Engine Implementation Tasks (`tasks.md`)

## Phase 1: Package Structure & Data Contracts (`src/margin_engine/contracts.py`)

- [ ] 1.1 Create `src/margin_engine/contracts.py` and define `BPS_DENOMINATOR: Final[int] = 10_000`, `AssetClass(StrEnum)` (`CASH = "cash"`, `TREASURY = "treasury"`, `CORP_BOND = "corp_bond"`, `EQUITY = "equity"`, `CRYPTO = "crypto"`), and `MarginStatus(StrEnum)` (`HEALTHY = "healthy"`, `WARNING = "warning"`, `LIQUIDATE = "liquidate"`) (REQ-001, REQ-002).
- [ ] 1.2 Define the immutable collateral weight lookup table `COLLATERAL_WEIGHT_BPS: Final[Mapping[AssetClass, int]]` wrapped in `MappingProxyType` mapping `CASH: 10_000`, `TREASURY: 9_500`, `CORP_BOND: 8_000`, `EQUITY: 7_000`, and `CRYPTO: 4_000` in `src/margin_engine/contracts.py` (REQ-011).
- [ ] 1.3 Define Pydantic v2 models `CollateralPosition(BaseModel)` (`model_config = ConfigDict(extra="forbid")`, `symbol: str`, `asset_class: AssetClass`, `market_value_cents: int = Field(ge=0)`) and `MarginSnapshot(BaseModel)` (`model_config = ConfigDict(extra="forbid")`, `effective_collateral_cents: int`, `required_margin_cents: int`, `shortfall_cents: int`, `status: MarginStatus`) in `src/margin_engine/contracts.py` (REQ-003, REQ-004, REQ-005, REQ-006).

## Phase 2: Margin Policy Evaluator (`src/margin_engine/evaluator.py`) & Exports

- [ ] 2.1 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` and read-only `maintenance_bps` and `warning_buffer_bps` properties in `src/margin_engine/evaluator.py`, explicitly rejecting `bool` and non-`int` inputs and enforcing `1 <= maintenance_bps <= 10_000` and `0 <= warning_buffer_bps <= 10_000` with descriptive `ValueError` exceptions (REQ-007, REQ-008, REQ-009).
- [ ] 2.2 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` in `src/margin_engine/evaluator.py`: validate `loan_cents` is a non-boolean `int >= 0` (raising `ValueError` otherwise), compute per-position integer-truncated `effective_collateral_cents` via `COLLATERAL_WEIGHT_BPS`, compute exact integer `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents`, and classify `status` as `LIQUIDATE`, `WARNING`, or `HEALTHY` without any `float` arithmetic (REQ-010 through REQ-019).
- [ ] 2.3 Create `src/margin_engine/__init__.py` re-exporting `AssetClass`, `MarginStatus`, `CollateralPosition`, `MarginSnapshot`, and `MarginPolicyEvaluator`.

## Phase 3: Unit & Acceptance Testing (`tests/test_margin_engine.py`)

- [ ] 3.1 Add contract and enum unit tests in `tests/test_margin_engine.py` verifying `AssetClass` and `MarginStatus` string values, `COLLATERAL_WEIGHT_BPS` weights and immutability, `CollateralPosition` `market_value_cents >= 0` validation (including `0` accepted and `< 0` rejected), and `extra="forbid"` rejection via constructor kwargs and `model_validate_json` for both `CollateralPosition` and `MarginSnapshot` (REQ-001 through REQ-006, REQ-011).
- [ ] 3.2 Add parameterized input validation tests in `tests/test_margin_engine.py` verifying `ValueError` for invalid `maintenance_bps` (`0`, `-1`, `10_001`, `True`, `False`), invalid `warning_buffer_bps` (`-1`, `10_001`, `True`, `False`), and invalid `loan_cents` (`-1`, `-100_000`, `True`, `False`), as well as valid boundary acceptance for `maintenance_bps` in `{1, 10_000}` and `warning_buffer_bps` in `{0, 10_000}` (REQ-008, REQ-009, REQ-010).
- [ ] 3.3 Add acceptance scenario and boundary transition tests in `tests/test_margin_engine.py` covering `HEALTHY` (`CASH` + `EQUITY`), `WARNING` (`CRYPTO`), `LIQUIDATE` with positive shortfall (`CORP_BOND`), exact boundary transitions (`req - 1`, `req`, `warn - 1`, `warn`), and default `warning_buffer_bps=0` collapsing the warning band (REQ-012 through REQ-018).
- [ ] 3.4 Add exact integer arithmetic and edge-case tests in `tests/test_margin_engine.py` covering per-position floor truncation conservation (two 1-cent `TREASURY` positions yielding `effective_collateral_cents == 0`), empty portfolio with `loan_cents == 0` (`HEALTHY`) vs `loan_cents > 0` (`LIQUIDATE`), portfolios combining all five `AssetClass` types, and large integer balances (e.g., `10**18` cents) confirming zero floating-point precision loss (REQ-012, REQ-019).

## Phase 4: Verification & Compliance

- [ ] 4.1 Execute `pytest` against `tests/test_margin_engine.py` and confirm all unit and acceptance tests pass.
- [ ] 4.2 Review `src/margin_engine/contracts.py`, `src/margin_engine/evaluator.py`, and `src/margin_engine/__init__.py` against `spec.md`, `design.md`, and the Project Engineering Constitution (exact public signatures, Python 3.14 type annotations, no `float` arithmetic, lookup table instead of `if/elif`, no swallowed exceptions), and update all completed items in `tasks.md` from `- [ ]` to `- [x]`.
