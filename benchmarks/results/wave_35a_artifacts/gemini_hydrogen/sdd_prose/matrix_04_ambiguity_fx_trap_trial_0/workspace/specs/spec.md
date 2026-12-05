# Specification: Multi-Currency FX Cross-Rate Settlement Engine (`src/fx_settle/engine.py`)

## 1. Overview

This specification defines `src/fx_settle/engine.py`, an institutional multi-currency foreign exchange (FX) settlement engine. The engine resolves direct, inverse, and triangulated cross-rate FX quotes, enforces strict stale-quote and expiration protection, computes institutional half-to-even (`ROUND_HALF_EVEN`) rounded settlement amounts using exact integer minor-unit arithmetic (zero `float` usage), and calculates maker rebates in basis points (`bps`).

---

## 2. Persona User Stories

- **Story 1 — Institutional FX Trader (Cross-Rate Settlement):**
  As an institutional FX trader, I want to settle a trade between any two supported currencies using either a direct quote or a triangulated cross-rate path through a pivot currency, so that all multi-currency obligations settle deterministically in exact minor units.

- **Story 2 — Market Maker (Maker Rebates):**
  As a liquidity provider (maker), I want my settled trades to accrue an exact basis-point (`bps`) rebate computed in minor units with institutional rounding, so that my fee rebates are transparent, auditable, and free of floating-point drift.

- **Story 3 — Risk & Compliance Officer (Stale-Quote Protection):**
  As a risk and compliance officer, I want the settlement engine to reject expired quotes, quotes exceeding the maximum allowable age, and quotes with invalid or future-dated timestamps, so that the firm is protected from off-market fills and latency arbitrage.

- **Story 4 — Platform Engineer (Strict Type & Schema Safety):**
  As a platform engineer, I want all inputs and outputs modeled with strict Pydantic v2 models (`extra="forbid"`), `StrEnum` identifiers, and explicit `ValueError` exceptions, so that malformed payloads and unexpected fields fail fast.

---

## 3. EARS Requirements

### 3.1 Input Validation & Schema Containment
- **REQ-01:** WHEN a caller constructs `FXQuote`, `SettlementRequest`, `SettlementLeg`, or `SettlementResult` with unexpected or unknown fields, THE SYSTEM SHALL reject the payload with a Pydantic `ValidationError` (`extra="forbid"`).
- **REQ-02:** WHEN a monetary amount (`base_amount_minor`) is zero or negative, or `rebate_bps` is negative or exceeds `10_000`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-03:** WHEN a quote rate is provided as a Python `float` or is non-positive (`<= 0`), THE SYSTEM SHALL reject it with a `ValueError` (or `ValidationError` wrapping `ValueError`).
- **REQ-04:** WHEN `SettlementRequest.base_currency` equals `SettlementRequest.quote_currency`, THE SYSTEM SHALL raise a `ValueError`.

### 3.2 Stale-Quote & Expiration Protection
- **REQ-05:** WHEN a quote's `expires_at` timestamp is strictly earlier than `request.settled_at` (`request.settled_at > quote.expires_at`), THE SYSTEM SHALL treat the quote as expired and exclude it or raise a `ValueError` if no fresh valid path exists.
- **REQ-06:** WHEN the elapsed time between `quote.quoted_at` and `request.settled_at` exceeds `max_quote_age_seconds` (`(request.settled_at - quote.quoted_at).total_seconds() > max_quote_age_seconds`), THE SYSTEM SHALL treat the quote as stale and exclude it or raise a `ValueError`.
- **REQ-07:** WHEN `quote.quoted_at > request.settled_at` (future-dated quote relative to settlement time) or `quote.expires_at < quote.quoted_at`, THE SYSTEM SHALL treat the quote as invalid/unusable for settlement.
- **REQ-08:** WHEN `FXQuote` or `SettlementRequest` datetimes are timezone-naive (`tzinfo is None`), THE SYSTEM SHALL reject them with a `ValueError`.

### 3.3 Multi-Currency Cross-Rate Resolution
- **REQ-09:** WHEN a fresh, non-expired direct quote exists for `(base_currency, quote_currency)`, THE SYSTEM SHALL settle using that direct leg.
- **REQ-10:** WHEN no direct quote exists, THE SYSTEM SHALL attempt to resolve an inverse quote `(quote_currency, base_currency)` using exact rational inversion (`1 / rate`) or a two-leg cross-rate path via `pivot_currency` (`base_currency -> pivot_currency -> quote_currency`), guarding against cycles and bounding path length to at most 2 legs.
- **REQ-11:** WHEN multiple valid quotes exist for the same directed pair, THE SYSTEM SHALL deterministically select the quote with the most recent `quoted_at` timestamp (breaking ties by `quote_id` ascending).
- **REQ-12:** WHEN no valid, non-stale, non-expired direct, inverse, or triangulated path exists between `base_currency` and `quote_currency`, THE SYSTEM SHALL raise a `ValueError` detailing the missing or stale/expired leg(s).

### 3.4 Exact Arithmetic, Institutional Rounding & Maker Rebates
- **REQ-13:** THE SYSTEM SHALL perform all monetary minor-unit calculations and pro-rata/rebate splits using exact integer (`int`) and exact rational (`fractions.Fraction` / `decimal.Decimal`) arithmetic, never using `float`.
- **REQ-14:** WHEN converting `base_amount_minor` across one or more legs to `quote_currency` minor units, THE SYSTEM SHALL scale using each currency's exact minor-unit exponent (`CURRENCY_DECIMALS` lookup table: e.g., `USD: 2`, `EUR: 2`, `GBP: 2`, `CHF: 2`, `CAD: 2`, `AUD: 2`, `JPY: 0`) and apply institutional banker's rounding (`ROUND_HALF_EVEN`) at the final settlement output of each leg / total quote amount.
- **REQ-15:** WHEN `rebate_bps > 0`, THE SYSTEM SHALL compute `maker_rebate_minor` from `gross_quote_amount_minor` using exact integer arithmetic `(gross_quote_amount_minor * rebate_bps)` divided by `10_000` with exact integer half-to-even (`ROUND_HALF_EVEN`) rounding.
- **REQ-16:** THE SYSTEM SHALL compute `net_quote_amount_minor` consistently according to `SettlementSide`:
  - For `SettlementSide.BUY` (taker buys `base_currency`, pays `quote_currency` to maker): `net_quote_amount_minor = gross_quote_amount_minor + maker_rebate_minor` (or if rebate is deducted from taker cost / credited to maker: `net_quote_amount_minor = gross_quote_amount_minor - maker_rebate_minor` — specifically, `maker_rebate_minor` is the rebate credited to the maker out of gross settlement flow, so `net_quote_amount_minor = gross_quote_amount_minor - maker_rebate_minor`, strictly conserving `gross_quote_amount_minor == net_quote_amount_minor + maker_rebate_minor`).

---

## 4. Public Module, Type & Function Signatures (`src/fx_settle/engine.py`)

```python
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Sequence

from pydantic import BaseModel, ConfigDict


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

## 5. Acceptance Scenarios

#### Scenario: Direct FX Settlement with Maker Rebate
- **GIVEN** an `FXSettlementEngine` loaded with a fresh direct quote `EUR/USD` at `rate = Decimal("1.1000")` (`quoted_at` 5s before `settled_at`, `expires_at` 25s after `settled_at`),
- **WHEN** `settle()` is called with `base_currency=Currency.EUR`, `quote_currency=Currency.USD`, `base_amount_minor=1_000_00` (€1,000.00), and `rebate_bps=5` (5 bps = 0.05%),
- **THEN** `gross_quote_amount_minor` is `1_100_00` ($1,100.00), `maker_rebate_minor` is `55` ($0.55), `net_quote_amount_minor` is `1_099_45` ($1,099.45), and `gross_quote_amount_minor == net_quote_amount_minor + maker_rebate_minor`.

#### Scenario: Multi-Currency Cross-Rate Triangulation with Zero-Decimal Currency
- **GIVEN** an `FXSettlementEngine` with `pivot_currency=Currency.USD`, a fresh `EUR/USD` quote at `Decimal("1.10")`, and a fresh `USD/JPY` quote at `Decimal("150.25")`,
- **WHEN** `settle()` is called for `EUR/JPY` with `base_amount_minor=100_00` (€100.00) and `rebate_bps=0`,
- **THEN** the engine triangulates `EUR -> USD -> JPY` in 2 legs, converts `€100.00` to `$110.00` (`11_000` USD minor units) and then to `¥16,528` (`16527.5` rounded half-to-even to `16_528` JPY minor units with 0 decimals).

#### Scenario: Institutional Half-to-Even Rounding on Exact Halfway Boundary
- **GIVEN** a quote `USD/JPY` at `Decimal("100.50")` (or a rebate calculation yielding `.5` minor units, e.g., `gross_quote_amount_minor=10_000`, `rebate_bps=1` -> `1.0`; `gross_quote_amount_minor=5_000`, `rebate_bps=1` -> `0.5`, and `gross_quote_amount_minor=15_000`, `rebate_bps=1` -> `1.5`),
- **WHEN** `settle()` computes the rounded integer minor units,
- **THEN** `0.5` rounds half-to-even to `0`, and `1.5` rounds half-to-even to `2`.

#### Scenario: Expired Quote Rejection
- **GIVEN** a quote whose `expires_at` is `2026-12-04T12:00:10Z` and no other valid quote exists for the pair,
- **WHEN** `settle()` is called with `settled_at=2026-12-04T12:00:11Z`,
- **THEN** the engine rejects the expired quote and raises `ValueError`.

#### Scenario: Stale Quote Rejection (Exceeds `max_quote_age_seconds`)
- **GIVEN** an `FXSettlementEngine` configured with `max_quote_age_seconds=30` and a quote with `quoted_at=2026-12-04T12:00:00Z` and `expires_at=2026-12-04T12:05:00Z`,
- **WHEN** `settle()` is called with `settled_at=2026-12-04T12:00:31Z` (age = 31s > 30s),
- **THEN** the engine rejects the stale quote and raises `ValueError` even though `expires_at` has not yet passed.

#### Scenario: Strict Schema & Float Rejection
- **GIVEN** a payload with an unexpected JSON key (e.g. `{"extra_field": 1}`) or a `float` rate,
- **WHEN** constructing `FXQuote` or `SettlementRequest`,
- **THEN** Pydantic validation fails immediately with `ValidationError` / `ValueError`.
