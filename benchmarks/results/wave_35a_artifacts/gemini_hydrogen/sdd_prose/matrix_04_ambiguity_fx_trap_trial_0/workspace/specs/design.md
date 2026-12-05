# design.md
# Architecture & Design: Multi-Currency FX Cross-Rate Settlement Engine (`src/fx_settle/engine.py`)

## 1. Module Architecture & Package Layout

The settlement engine is organized as a focused, single-responsibility Python 3.14 package:

```text
src/
  fx_settle/
    __init__.py      # Re-exports public enums, models, constants, and FXSettlementEngine
    engine.py        # Core domain models, exact arithmetic helpers, path resolver, and engine
tests/
  test_engine.py     # Unit and edge-case pytest suite covering REQ-01 through REQ-16
```

### Design Principles
- **Strict Schema Containment:** All data models inherit from `pydantic.BaseModel` with `ConfigDict(extra="forbid", frozen=True)` so unexpected fields fail fast with `ValidationError` and instances are immutable.
- **Zero-Float Financial Arithmetic:** Monetary minor-unit conversions and basis-point rebate calculations use `int` and `fractions.Fraction` exclusively. `float` inputs are explicitly rejected before coercion.
- **Deterministic Graph Resolution:** Cross-rate resolution is bounded to at most 2 legs (direct, inverse, or 2-leg triangulation via `pivot_currency`), preventing cycles and guaranteeing deterministic quote selection.

---

## 2. Public Types, Constants & Signatures (`src/fx_settle/engine.py`)

### 2.1 Enums & Lookup Tables

```python
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import Any, Sequence

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class Currency(StrEnum):
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"
    JPY = "JPY"
    CHF = "CHF"
    CAD = "CAD"
    AUD = "AUD"


CURRENCY_DECIMALS: dict[Currency, int] = {
    Currency.USD: 2,
    Currency.EUR: 2,
    Currency.GBP: 2,
    Currency.JPY: 0,
    Currency.CHF: 2,
    Currency.CAD: 2,
    Currency.AUD: 2,
}


class SettlementSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
```

### 2.2 Domain Models

```python
class FXQuote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    quote_id: str
    base_currency: Currency
    quote_currency: Currency
    rate: Decimal
    quoted_at: datetime
    expires_at: datetime


class SettlementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str
    base_currency: Currency
    quote_currency: Currency
    base_amount_minor: int
    side: SettlementSide
    maker_id: str
    rebate_bps: int = 0
    settled_at: datetime


class SettlementLeg(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    quote_id: str
    base_currency: Currency
    quote_currency: Currency
    inverted: bool
    effective_rate: Decimal
    input_minor: int
    output_minor: int


class SettlementResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str
    base_currency: Currency
    quote_currency: Currency
    base_amount_minor: int
    gross_quote_amount_minor: int
    maker_rebate_minor: int
    net_quote_amount_minor: int
    legs: list[SettlementLeg]
    settled_at: datetime
```

### 2.3 Validation Rules on Models

- **`FXQuote`:**
  - `quote_id`: non-empty string after stripping (`ValueError` if empty).
  - `rate` (`mode="before"`): reject `isinstance(v, (float, bool))` with `ValueError("Quote rate must not be a float or bool")` before Pydantic coerces `float` to `Decimal` (REQ-03).
  - `rate` (`mode="after"`): require `v.is_finite() and v > Decimal(0)` (`ValueError` otherwise) (REQ-03).
  - `quoted_at`, `expires_at`: require timezone-aware `datetime` (`dt.tzinfo is not None and dt.utcoffset() is not None`) (REQ-08).
  - Model validator (`mode="after"`): require `base_currency != quote_currency` (`ValueError` otherwise).
- **`SettlementRequest`:**
  - `request_id`, `maker_id`: non-empty strings.
  - `base_amount_minor` (`mode="before"`): reject `isinstance(v, (bool, float))` with `ValueError`; (`mode="after"`): require `v > 0` (REQ-02).
  - `rebate_bps` (`mode="before"`): reject `isinstance(v, (bool, float))` with `ValueError`; (`mode="after"`): require `0 <= v <= 10_000` (REQ-02).
  - `settled_at`: require timezone-aware `datetime` (REQ-08).
  - Model validator (`mode="after"`): require `base_currency != quote_currency` (REQ-04).

### 2.4 Engine Public Interface

```python
class FXSettlementEngine:
    def __init__(
        self,
        quotes: Sequence[FXQuote],
        *,
        max_quote_age_seconds: int = 30,
        pivot_currency: Currency = Currency.USD,
    ) -> None: ...

    def resolve_cross_rate_path(
        self,
        base: Currency,
        quote: Currency,
        as_of: datetime,
    ) -> list[tuple[FXQuote, bool]]: ...

    def settle(self, request: SettlementRequest) -> SettlementResult: ...
```

---

## 3. Core Algorithms

### 3.1 Quote Indexing & Stale/Expiration Filtering

1. **Engine Initialization (`__init__`):**
   - Validate `max_quote_age_seconds >= 0` (and not `bool`); raise `ValueError` otherwise.
   - Index `quotes` into `dict[tuple[Currency, Currency], list[FXQuote]]` keyed by `(q.base_currency, q.quote_currency)` for $O(1)$ pair lookup.
2. **Quote Validity Check (`_classify_quote(quote, as_of)`):**
   Given timezone-aware `as_of`:
   - **Invalid timeline:** `quote.expires_at < quote.quoted_at` $\rightarrow$ unusable (`invalid_window`) (REQ-07).
   - **Future-dated:** `quote.quoted_at > as_of` $\rightarrow$ unusable (`future_dated`) (REQ-07).
   - **Expired:** `as_of > quote.expires_at` $\rightarrow$ unusable (`expired`) (REQ-05).
   - **Stale:** `(as_of - quote.quoted_at) > timedelta(seconds=self._max_quote_age_seconds)` $\rightarrow$ unusable (`stale`) (REQ-06).
   - Note: Using `timedelta` comparison avoids floating-point conversion via `.total_seconds()`.
3. **Deterministic Selection (`_select_best_quote`):**
   Among all valid quotes for a directed pair `(u, v)` (REQ-11):
   - Find `latest_ts = max(q.quoted_at for q in valid_quotes)`.
   - Select `min((q for q in valid_quotes if q.quoted_at == latest_ts), key=lambda q: q.quote_id)`.
   - This guarantees deterministic selection by most recent `quoted_at` descending, breaking ties by `quote_id` ascending, with zero `float` usage.

### 3.2 Bounded Cross-Rate Path Resolution (`resolve_cross_rate_path`)

1. Validate `as_of` is timezone-aware (`ValueError` if naive) and `base != quote` (`ValueError` if equal).
2. **Step 1 — Direct Pair `(base, quote)` (REQ-09):**
   - Look up valid quotes for `(base, quote)`. If found, return `[(best_quote, False)]`.
3. **Step 2 — Inverse Pair `(quote, base)` (REQ-10):**
   - Look up valid quotes for `(quote, base)`. If found, return `[(best_quote, True)]`.
4. **Step 3 — Two-Leg Triangulation via `self._pivot_currency` (REQ-10):**
   - Guard against cycles: only attempt triangulation when `pivot != base and pivot != quote`.
   - Resolve Leg 1 `(base -> pivot)`: prefer valid direct `(base, pivot)`, else valid inverse `(pivot, base)`.
   - Resolve Leg 2 `(pivot -> quote)`: prefer valid direct `(pivot, quote)`, else valid inverse `(quote, pivot)`.
   - If both Leg 1 and Leg 2 resolve, return `[leg1, leg2]` (strictly bounded to 2 legs).
5. **Step 4 — Failure Reporting (REQ-12):**
   - Collect rejection reasons (`missing`, `expired`, `stale`, `future_dated`, `invalid_window`) for candidate direct, inverse, and pivot legs and raise a descriptive `ValueError`.

### 3.3 Exact Minor-Unit Conversion & Banker's Rounding (`ROUND_HALF_EVEN`)

All monetary calculations use `int` and `fractions.Fraction`:

1. **Exact Half-to-Even Integer Rounding Helper (`_round_half_even_fraction(value: Fraction) -> int`):**
   ```python
   def _round_half_even_fraction(value: Fraction) -> int:
       if value < 0:
           return -_round_half_even_fraction(-value)
       num = value.numerator
       den = value.denominator
       quotient, remainder = divmod(num, den)
       twice_remainder = 2 * remainder
       if twice_remainder > den:
           return quotient + 1
       if twice_remainder < den:
           return quotient
       # Exact .5 tie: round to even quotient
       return quotient + (quotient & 1)
   ```
   - Guarantees exact half-to-even rounding with zero floating-point intermediate values.

2. **Per-Leg Conversion (`_convert_leg_minor`):**
   - Let `leg_base`, `leg_quote` be the effective direction of the leg (`(q.base_currency, q.quote_currency)` if `not inverted`, else `(q.quote_currency, q.base_currency)`).
   - `exact_rate = Fraction(q.rate)` if `not inverted` else `Fraction(1, 1) / Fraction(q.rate)`.
   - Minor-unit decimal scaling:
     `d_in = CURRENCY_DECIMALS[leg_base]`
     `d_out = CURRENCY_DECIMALS[leg_quote]`
     `exact_output = Fraction(input_minor) * exact_rate * Fraction(10 ** d_out, 10 ** d_in)`
   - `output_minor = _round_half_even_fraction(exact_output)` (REQ-14).
   - `effective_rate`: `q.rate` if `not inverted`, else `Decimal(1) / q.rate` (for audit metadata on `SettlementLeg`).
   - In a 2-leg path, `leg2.input_minor = leg1.output_minor`, and `gross_quote_amount_minor = leg2.output_minor`.

3. **Maker Rebate & Net Settlement Conservation (REQ-15, REQ-16):**
   - `gross_quote_amount_minor = legs[-1].output_minor`
   - If `request.rebate_bps == 0`: `maker_rebate_minor = 0`
   - Else: `maker_rebate_minor = _round_half_even_fraction(Fraction(gross_quote_amount_minor * request.rebate_bps, 10_000))`
   - `net_quote_amount_minor = gross_quote_amount_minor - maker_rebate_minor`
   - Conservation invariant: `gross_quote_amount_minor == net_quote_amount_minor + maker_rebate_minor` holds identically.

---

## 4. Error-Handling Matrix

| Condition | Exception Type | Requirement |
|---|---|---|
| Unknown/extra field in any model | `pydantic.ValidationError` | REQ-01 |
| `base_amount_minor <= 0` or `bool`/`float` | `pydantic.ValidationError` / `ValueError` | REQ-02 |
| `rebate_bps < 0` or `rebate_bps > 10_000` or `bool`/`float` | `pydantic.ValidationError` / `ValueError` | REQ-02 |
| `FXQuote.rate` is `float`, `bool`, non-finite, or `<= 0` | `pydantic.ValidationError` / `ValueError` | REQ-03 |
| `base_currency == quote_currency` | `pydantic.ValidationError` / `ValueError` | REQ-04 |
| Timezone-naive `datetime` in quote, request, or `as_of` | `pydantic.ValidationError` / `ValueError` | REQ-08 |
| `max_quote_age_seconds < 0` | `ValueError` | REQ-06 |
| All candidate paths missing, expired, stale, or future-dated | `ValueError` (with leg diagnostics) | REQ-05, REQ-06, REQ-07, REQ-12 |

---

## 5. Verification Plan (`tests/test_engine.py`)

- **Schema & Type Safety:** Extra fields rejected on all 4 models; `float` and `bool` rejected on `rate`, `base_amount_minor`, `rebate_bps`; naive datetimes rejected; `base_currency == quote_currency` rejected.
- **Direct, Inverse & Triangulated Paths:** Direct settlement with `rebate_bps`; inverse quote (`1 / rate`); 2-leg triangulation (`EUR -> USD -> JPY`) with zero-decimal `JPY`; tie-breaking by `quoted_at` descending then `quote_id` ascending.
- **Stale & Expiration Guards:** Expired quote (`settled_at > expires_at`), stale quote (`settled_at - quoted_at > max_quote_age_seconds`), future-dated quote (`quoted_at > settled_at`), inverted quote window (`expires_at < quoted_at`), and fallback from stale direct quote to fresh triangulated path.
- **Exact Rounding & Conservation:** Exact `.5` tie boundaries rounding to even (`0.5 -> 0`, `1.5 -> 2`, `16527.5 -> 16528`), `rebate_bps = 0` and `10_000`, and strict conservation `gross == net + rebate`.