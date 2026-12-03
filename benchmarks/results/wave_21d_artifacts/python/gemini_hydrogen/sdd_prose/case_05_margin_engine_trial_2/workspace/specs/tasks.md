# Tasks (`tasks.md`)

## 1. Domain Contracts (`src/margin_engine/contracts.py`)

- [x] 1.1 Create `src/margin_engine/__init__.py` and `src/margin_engine/contracts.py` defining `BPS_DENOMINATOR = 10_000`, `AssetClass(StrEnum)` (`CASH`, `TREASURY`, `CORP_BOND`, `EQUITY`, `CRYPTO`), and `MarginStatus(StrEnum)` (`HEALTHY`, `WARNING`, `LIQUIDATE`).
- [x] 1.2 Define `ASSET_CLASS_ADVANCE_BPS: Final[dict[AssetClass, int]]` mapping `CASH` to `10_000`, `TREASURY` to `9_500`, `CORP_BOND` to `8_000`, `EQUITY` to `7_000`, and `CRYPTO` to `4_000`.
- [x] 1.3 Define `CollateralPosition` and `MarginSnapshot` as frozen Pydantic v2 `BaseModel` classes with `ConfigDict(extra="forbid", frozen=True)` and `market_value_cents: int = Field(ge=0)`.

## 2. Margin Policy Evaluator (`src/margin_engine/evaluator.py`)

- [x] 2.1 Implement strict integer validation helper in `src/margin_engine/evaluator.py` that rejects `bool`, non-`int`, and out-of-range values with descriptive `ValueError` exceptions.
- [x] 2.2 Implement `MarginPolicyEvaluator.__init__(self, maintenance_bps: int, warning_buffer_bps: int = 0) -> None` validating `maintenance_bps` in `1..10_000` inclusive and `warning_buffer_bps` in `0..10_000` inclusive.
- [x] 2.3 Implement `MarginPolicyEvaluator.evaluate(self, positions: tuple[CollateralPosition, ...], loan_cents: int) -> MarginSnapshot` validating `loan_cents >= 0`, computing exact integer `effective_collateral_cents`, `required_margin_cents`, `warning_threshold_cents`, and `shortfall_cents`, and classifying `MarginStatus` (`LIQUIDATE`, `WARNING`, `HEALTHY`).

## 3. Unit Tests & Verification (`tests/test_margin_engine.py`)

- [x] 3.1 Write `pytest` unit tests in `tests/test_margin_engine.py` covering `HEALTHY` mixed-asset portfolios, `WARNING` band classification, and `LIQUIDATE` shortfall calculation (`REQ-1`, `REQ-2`, `REQ-3`).
- [x] 3.2 Write `pytest` unit tests for exact integer floor truncation, `warning_buffer_bps=0` boundary (`eff == req` yields `HEALTHY`), empty `positions=()`, and `loan_cents=0` (`REQ-1`, `REQ-2`, `REQ-3`, `REQ-6`).
- [x] 3.3 Write `pytest` unit tests for parameter and contract validation: out-of-range/`bool`/non-`int` `maintenance_bps` and `warning_buffer_bps`, invalid `loan_cents`, negative `market_value_cents`, and unexpected fields on `CollateralPosition` and `MarginSnapshot` (`REQ-4`, `REQ-5`).
- [x] 3.4 Run `pytest` on `tests/test_margin_engine.py` and confirm all test cases pass.
