# tasks.md
# Implementation Tasks: Multi-Currency FX Cross-Rate Settlement Engine (`src/fx_settle/engine.py`)

## Phase 1: Package Scaffolding & Domain Models

- [x] 1.1 Create `src/fx_settle/__init__.py` and `src/fx_settle/engine.py` package layout, re-exporting `Currency`, `CURRENCY_DECIMALS`, `SettlementSide`, `FXQuote`, `SettlementRequest`, `SettlementLeg`, `SettlementResult`, and `FXSettlementEngine`.
- [x] 1.2 Implement `Currency` (`StrEnum`), `CURRENCY_DECIMALS` (`dict[Currency, int]`), and `SettlementSide` (`StrEnum`) lookup definitions in `src/fx_settle/engine.py`.
- [x] 1.3 Implement immutable Pydantic v2 models `FXQuote`, `SettlementRequest`, `SettlementLeg`, and `SettlementResult` with `ConfigDict(extra="forbid", frozen=True)` and exact field annotations.
- [x] 1.4 Implement field and model validators on `FXQuote` and `SettlementRequest` to reject `float`/`bool` inputs on `rate`, `base_amount_minor`, and `rebate_bps`, enforce `rate > 0` and finite, `base_amount_minor > 0`, `0 <= rebate_bps <= 10_000`, non-empty string identifiers, `base_currency != quote_currency`, and timezone-aware `datetime` objects (`tzinfo is not None and utcoffset() is not None`).

## Phase 2: Exact Arithmetic & Rounding Helpers

- [x] 2.1 Implement `_round_half_even_fraction(value: Fraction) -> int` using exact integer `divmod` and parity tie-breaking (`ROUND_HALF_EVEN`) with zero `float` arithmetic.
- [x] 2.2 Implement `_convert_leg_minor(...)` using `fractions.Fraction` and `CURRENCY_DECIMALS` scaling (`Fraction(10 ** d_out, 10 ** d_in)`) to compute exact integer `output_minor` and `effective_rate` (`q.rate` or `Decimal(1) / q.rate`).

## Phase 3: Quote Validation, Indexing & Cross-Rate Resolution

- [x] 3.1 Implement `FXSettlementEngine.__init__(quotes, *, max_quote_age_seconds=30, pivot_currency=Currency.USD)` validating `max_quote_age_seconds >= 0` (and not `bool`) and indexing quotes by `(base_currency, quote_currency)`.
- [x] 3.2 Implement `_classify_quote(quote, as_of)` using `datetime.timedelta` comparisons to classify unusable quotes (`invalid_window`, `future_dated`, `expired`, `stale`).
- [x] 3.3 Implement `_select_best_quote(valid_quotes)` to deterministically select the quote with the most recent `quoted_at` descending, breaking ties by `quote_id` ascending.
- [x] 3.4 Implement `FXSettlementEngine.resolve_cross_rate_path(base, quote, as_of)` validating timezone-aware `as_of` and `base != quote`, resolving direct `(base, quote)`, inverse `(quote, base)`, or 2-leg triangulation via `pivot_currency` (guarding against cycles with `pivot != base and pivot != quote`), and raising a descriptive `ValueError` with leg diagnostics when no valid path exists.

## Phase 4: Settlement Execution & Maker Rebate Conservation

- [x] 4.1 Implement `FXSettlementEngine.settle(request)` to resolve the cross-rate path at `request.settled_at`, chain leg `input_minor` to `output_minor` into `SettlementLeg` instances, and compute `gross_quote_amount_minor`.
- [x] 4.2 Compute `maker_rebate_minor` via `_round_half_even_fraction(Fraction(gross_quote_amount_minor * request.rebate_bps, 10_000))` (or `0` when `rebate_bps == 0`), compute `net_quote_amount_minor = gross_quote_amount_minor - maker_rebate_minor` preserving `gross_quote_amount_minor == net_quote_amount_minor + maker_rebate_minor`, and return `SettlementResult`.

## Phase 5: Unit & Edge-Case Verification (`tests/test_engine.py`)

- [x] 5.1 Write unit tests in `tests/test_engine.py` for schema and input validation: `extra="forbid"` (`ValidationError`) on all four models, `float`/`bool` rejection on `rate`, `base_amount_minor`, and `rebate_bps`, non-positive `rate`/`base_amount_minor`, out-of-range `rebate_bps`, timezone-naive `datetime` rejection, and `base_currency == quote_currency` rejection.
- [x] 5.2 Write unit tests for cross-rate resolution: direct settlement, inverse quote (`1 / rate`), 2-leg triangulation (`EUR -> USD -> JPY` with zero-decimal `JPY`), deterministic tie-breaking (`quoted_at` descending then `quote_id` ascending), and fallback from stale/expired direct quote to fresh triangulated path.
- [x] 5.3 Write unit tests for stale-quote and expiration guards: `expired` (`settled_at > expires_at`), `stale` (`settled_at - quoted_at > max_quote_age_seconds`), `future_dated` (`quoted_at > settled_at`), `invalid_window` (`expires_at < quoted_at`), negative `max_quote_age_seconds`, and descriptive `ValueError` when no valid path exists.
- [x] 5.4 Write unit tests for exact `ROUND_HALF_EVEN` rounding on `.5` tie boundaries (`0.5 -> 0`, `1.5 -> 2`, `16527.5 -> 16528`), `rebate_bps` boundaries (`0`, `5`, `10_000`), and strict conservation (`gross_quote_amount_minor == net_quote_amount_minor + maker_rebate_minor`), then run `pytest` to verify all tests pass.
