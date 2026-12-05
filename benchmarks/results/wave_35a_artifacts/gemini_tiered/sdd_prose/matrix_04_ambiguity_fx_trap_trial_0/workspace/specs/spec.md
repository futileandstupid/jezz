# Specification: Multi-Currency FX Cross-Rate Settlement Engine (`src/fx_settle/engine.py`)

## 1. Overview

This specification defines the institutional multi-currency foreign exchange (FX) settlement engine located in `src/fx_settle/engine.py`. The engine settles direct, inverse, and multi-hop synthetic FX cross-rates using strictly exact integer arithmetic, enforces stale-quote and expiration protection, applies maker rebates and taker fees in basis points, and implements deterministic institutional rounding modes.

### Governance & Architectural Constraints
- **Runtime & Typing**: Python 3.14 with explicit type annotations on all public and internal functions and methods.
- **Data Modeling**: Structured records modeled with `pydantic.BaseModel` (`extra="forbid"`, immutable/frozen) and `enum.StrEnum`.
- **Exact Arithmetic**: Zero `float` usage for monetary amounts, exchange rates, basis-point fees/rebates, or rounding. All monetary quantities are represented as integer minor units (`int`), exchange rates as fixed-point scaled integers (`RATE_SCALE = 1_000_000`), and fee/rebate rates in integer basis points (`BPS_DENOMINATOR = 10_000`).
- **Fault Handling & Bounded Execution**: Raise descriptive `ValueError` exceptions on invalid inputs, stale quotes, or unreachable currency pairs. Graph traversal for cross-rate synthesis MUST guard against cycles and enforce a bounded hop limit.
- **Cohesion & Control Flow**: Use lookup tables (e.g., rounding dispatch tables) instead of long `if/elif` chains, and keep classes focused on single cohesive responsibilities.

---

## 2. User Stories

### US-1: Direct & Multi-Hop Cross-Rate Settlement
**As an** institutional FX settlement trader,
**I want** to settle trades across both directly quoted currency pairs and synthetically bridged multi-hop cross-currency pairs,
**so that** I can execute and settle any liquid currency pair without manually decomposing pivot legs.

### US-2: Maker Rebate & Taker Fee Settlement
**As a** liquidity provider (market maker) or liquidity consumer (taker),
**I want** maker rebates to be credited and taker fees to be debited in exact integer basis points against the settled target amount,
**so that** net institutional settlement balances are auditable and strictly conserve minor units.

### US-3: Stale-Quote & Expiration Protection
**As a** risk and compliance officer,
**I want** expired or not-yet-effective FX quotes to be excluded from settlement routing and rejected when no fresh route exists,
**so that** the institution never settles trades at stale off-market prices.

### US-4: Institutional Rounding Determinism
**As a** treasury operations engineer,
**I want** exact integer rounding with selectable institutional modes (`half_even`, `half_up`, `floor`, `ceiling`) and zero floating-point arithmetic,
**so that** sub-cent remainders are resolved deterministically and identically across environments.

### US-5: Bounded Graph Routing & Cycle Protection
**As a** quantitative risk engineer,
**I want** multi-hop FX cross-rate discovery to prevent infinite cycles and enforce a configurable maximum hop count,
**so that** settlement latency remains bounded even on dense or cyclic quote books.

---

## 3. EARS Functional Requirements

### 3.1 Data Modeling & Input Validation
- **REQ-001**: THE SYSTEM SHALL validate all structured inputs (`FxQuote`, `RebateSchedule`, `SettlementRequest`) using `pydantic.BaseModel` configured with `ConfigDict(extra="forbid", frozen=True)` so that malformed or unexpected fields are rejected.
- **REQ-002**: WHEN an `FxQuote` is constructed with `rate_scaled <= 0`, identical `base_currency` and `quote_currency`, an empty/non-3-letter uppercase ISO-style currency code, or `expires_at_ms <= quoted_at_ms`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-003**: WHEN a `SettlementRequest` is constructed with `source_amount_minor <= 0`, an invalid currency code, or `settlement_timestamp_ms < 0`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-004**: WHEN a `RebateSchedule` is constructed with `maker_rebate_bps < 0`, `taker_fee_bps < 0`, `maker_rebate_bps >= BPS_DENOMINATOR`, or `taker_fee_bps >= BPS_DENOMINATOR`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-005**: WHEN `FxSettlementEngine` is initialized with `max_hops < 1`, THE SYSTEM SHALL raise a `ValueError`.

### 3.2 Exact Integer Arithmetic & Institutional Rounding
- **REQ-006**: THE SYSTEM SHALL perform all exchange-rate conversions, cross-rate compositions, fee/rebate calculations, and rounding strictly using Python `int` arithmetic without converting any monetary value or rate to `float`.
- **REQ-007**: THE SYSTEM SHALL expose `round_integer_ratio(numerator: int, denominator: int, mode: RoundingMode = RoundingMode.HALF_EVEN) -> int` that computes exact rounded division using a lookup table mapping `RoundingMode` values to pure-integer rounding functions.
- **REQ-008**: WHEN `round_integer_ratio` is called with `denominator <= 0`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-009**: WHERE `mode` is `RoundingMode.HALF_EVEN`, THE SYSTEM SHALL round exact halfway ties (`2 * remainder == denominator`) to the nearest even integer.
- **REQ-010**: WHERE `mode` is `RoundingMode.HALF_UP`, THE SYSTEM SHALL round exact halfway ties (`2 * remainder == denominator`) away from zero.
- **REQ-011**: WHERE `mode` is `RoundingMode.FLOOR`, THE SYSTEM SHALL round toward negative infinity.
- **REQ-012**: WHERE `mode` is `RoundingMode.CEILING`, THE SYSTEM SHALL round toward positive infinity.

### 3.3 Stale-Quote & Expiration Protection
- **REQ-013**: THE SYSTEM SHALL treat an `FxQuote` as fresh (valid for settlement) if and only if `quote.quoted_at_ms <= request.settlement_timestamp_ms < quote.expires_at_ms`.
- **REQ-014**: WHEN `request.settlement_timestamp_ms >= quote.expires_at_ms`, THE SYSTEM SHALL classify the quote as expired/stale and exclude it from route resolution.
- **REQ-015**: WHEN `request.settlement_timestamp_ms < quote.quoted_at_ms`, THE SYSTEM SHALL classify the quote as not-yet-effective and exclude it from route resolution.
- **REQ-016**: WHEN no valid route exists between `source_currency` and `target_currency` using only fresh quotes, THE SYSTEM SHALL raise a `ValueError` indicating whether quotes were stale/expired or no currency path exists.

### 3.4 Direct, Inverse & Multi-Hop Cross-Rate Resolution
- **REQ-017**: WHEN `request.source_currency == request.target_currency`, THE SYSTEM SHALL settle at an effective rate of `RATE_SCALE` (`gross_target_amount_minor == source_amount_minor`), with `route_currencies == (source_currency,)` and `used_quote_ids == ()`, while still applying the configured maker rebate or taker fee.
- **REQ-018**: THE SYSTEM SHALL support both forward traversal of a fresh quote (`base_currency -> quote_currency`, multiplying by `rate_scaled / RATE_SCALE`) and inverse traversal (`quote_currency -> base_currency`, multiplying by `RATE_SCALE / rate_scaled`) using exact rational numerator/denominator accumulation (`int` numerator and `int` denominator) across hops before final rounding.
- **REQ-019**: WHEN multiple fresh quotes exist for the same directed currency edge, THE SYSTEM SHALL deterministically select the freshest quote (highest `quoted_at_ms`, breaking ties by highest `expires_at_ms`, then lexicographically smallest `quote_id`).
- **REQ-020**: WHEN resolving a cross-rate route, THE SYSTEM SHALL perform a breadth-first search (BFS) from `source_currency` to `target_currency` (yielding a shortest-hop route, with deterministic lexicographical neighbor ordering for tie-breaking), tracking visited currencies per path to prevent cycles and pruning any path exceeding `max_hops`.
- **REQ-021**: THE SYSTEM SHALL compute `gross_target_amount_minor` by applying `round_integer_ratio(source_amount_minor * path_numerator, path_denominator, request.rounding_mode)` once on the composed exact rational path, avoiding intermediate hop rounding drift.
- **REQ-022**: THE SYSTEM SHALL compute `effective_rate_scaled` as `round_integer_ratio(RATE_SCALE * path_numerator, path_denominator, request.rounding_mode)`.

### 3.5 Maker Rebates & Taker Fees
- **REQ-023**: WHERE `request.role == LiquidityRole.MAKER`, THE SYSTEM SHALL compute `fee_or_rebate_minor = round_integer_ratio(gross_target_amount_minor * rebate_schedule.maker_rebate_bps, BPS_DENOMINATOR, request.rounding_mode)` as a non-negative credit and set `net_target_amount_minor = gross_target_amount_minor + fee_or_rebate_minor`.
- **REQ-024**: WHERE `request.role == LiquidityRole.TAKER`, THE SYSTEM SHALL compute the fee magnitude `fee_minor = round_integer_ratio(gross_target_amount_minor * rebate_schedule.taker_fee_bps, BPS_DENOMINATOR, request.rounding_mode)`, record `fee_or_rebate_minor = -fee_minor` as a non-positive debit, and set `net_target_amount_minor = gross_target_amount_minor + fee_or_rebate_minor`.
- **REQ-025**: THE SYSTEM SHALL guarantee the exact conservation identity `net_target_amount_minor == gross_target_amount_minor + fee_or_rebate_minor` for every `SettlementResult`.

---

## 4. Public Module, Type & Function Signatures

Module path: `src/fx_settle/engine.py`

```python
from collections.abc import Sequence
from enum import StrEnum
from pydantic import BaseModel, ConfigDict

RATE_SCALE: int = 1_000_000
BPS_DENOMINATOR: int = 10_000
DEFAULT_MAX_HOPS: int = 4


class LiquidityRole(StrEnum):
    MAKER = "maker"
    TAKER = "taker"


class RoundingMode(StrEnum):
    HALF_EVEN = "half_even"
    HALF_UP = "half_up"
    FLOOR = "floor"
    CEILING = "ceiling"


class FxQuote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    quote_id: str
    base_currency: str
    quote_currency: str
    rate_scaled: int
    quoted_at_ms: int
    expires_at_ms: int


class RebateSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    maker_rebate_bps: int = 0
    taker_fee_bps: int = 0


class SettlementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trade_id: str
    source_currency: str
    target_currency: str
    source_amount_minor: int
    role: LiquidityRole
    settlement_timestamp_ms: int
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN


class SettlementResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trade_id: str
    source_currency: str
    target_currency: str
    source_amount_minor: int
    gross_target_amount_minor: int
    fee_or_rebate_minor: int
    net_target_amount_minor: int
    effective_rate_scaled: int
    route_currencies: tuple[str, ...]
    used_quote_ids: tuple[str, ...]
    role: LiquidityRole
    rounding_mode: RoundingMode


def round_integer_ratio(
    numerator: int,
    denominator: int,
    mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> int:
    ...


class FxSettlementEngine:
    def __init__(
        self,
        quotes: Sequence[FxQuote],
        rebate_schedule: RebateSchedule | None = None,
        max_hops: int = DEFAULT_MAX_HOPS,
    ) -> None:
        ...

    def settle(self, request: SettlementRequest) -> SettlementResult:
        ...
```

---

## 5. Acceptance Scenarios

#### Scenario: Direct currency pair settlement with maker rebate
- **GIVEN** an `FxSettlementEngine` loaded with a fresh quote `q1` (`EUR` -> `USD`, `rate_scaled=1_100_000`, `quoted_at_ms=1000`, `expires_at_ms=5000`) and a `RebateSchedule(maker_rebate_bps=5, taker_fee_bps=15)`
- **WHEN** `engine.settle(...)` is called for `trade_id="T-1"`, `source_currency="EUR"`, `target_currency="USD"`, `source_amount_minor=100_000`, `role=LiquidityRole.MAKER`, `settlement_timestamp_ms=2000`, `rounding_mode=RoundingMode.HALF_EVEN`
- **THEN** `gross_target_amount_minor == 110_000`, `fee_or_rebate_minor == 55`, `net_target_amount_minor == 110_055`, `effective_rate_scaled == 1_100_000`, `route_currencies == ("EUR", "USD")`, and `used_quote_ids == ("q1",)`.

#### Scenario: Direct currency pair settlement with taker fee
- **GIVEN** the same fresh `EUR` -> `USD` quote `q1` (`rate_scaled=1_100_000`) and `RebateSchedule(maker_rebate_bps=5, taker_fee_bps=15)`
- **WHEN** `engine.settle(...)` is called with `source_amount_minor=100_000`, `role=LiquidityRole.TAKER`, `settlement_timestamp_ms=2000`
- **THEN** `gross_target_amount_minor == 110_000`, `fee_or_rebate_minor == -165`, `net_target_amount_minor == 109_835`, and `net_target_amount_minor == gross_target_amount_minor + fee_or_rebate_minor`.

#### Scenario: Inverse quote derivation without floating-point drift
- **GIVEN** a single fresh quote `q1` (`EUR` -> `USD`, `rate_scaled=1_250_000`, `quoted_at_ms=1000`, `expires_at_ms=5000`) and zero fees/rebates
- **WHEN** `engine.settle(...)` is called for `source_currency="USD"`, `target_currency="EUR"`, `source_amount_minor=100_000`, `settlement_timestamp_ms=2000`
- **THEN** the engine traverses `q1` in reverse (`RATE_SCALE / 1_250_000 = 0.8`), returning `gross_target_amount_minor == 80_000`, `effective_rate_scaled == 800_000`, `route_currencies == ("USD", "EUR")`, and `used_quote_ids == ("q1",)`.

#### Scenario: Multi-hop synthetic cross-rate settlement with single final rounding
- **GIVEN** fresh quotes `q1` (`EUR` -> `USD`, `rate_scaled=1_100_000`) and `q2` (`USD` -> `JPY`, `rate_scaled=150_000_000`) valid at `settlement_timestamp_ms=2000`, and zero fees/rebates
- **WHEN** `engine.settle(...)` is called for `source_currency="EUR"`, `target_currency="JPY"`, `source_amount_minor=1_000`
- **THEN** the engine composes the exact rational rate `(1_100_000 * 150_000_000) / (1_000_000 * 1_000_000) = 165`, returning `gross_target_amount_minor == 165_000`, `effective_rate_scaled == 165_000_000`, `route_currencies == ("EUR", "USD", "JPY")`, and `used_quote_ids == ("q1", "q2")`.

#### Scenario: Stale and boundary-expired quotes are rejected
- **GIVEN** a quote `q_stale` (`EUR` -> `USD`, `rate_scaled=1_100_000`, `quoted_at_ms=1000`, `expires_at_ms=5000`)
- **WHEN** `engine.settle(...)` is called with `settlement_timestamp_ms=5000` (exact expiration boundary) or `settlement_timestamp_ms=6000` (past expiration)
- **THEN** the engine excludes `q_stale` and raises `ValueError` reporting that no fresh/unexpired quote path is available.

#### Scenario: Not-yet-effective future quote is rejected
- **GIVEN** a quote `q_future` (`EUR` -> `USD`, `rate_scaled=1_100_000`, `quoted_at_ms=3000`, `expires_at_ms=5000`)
- **WHEN** `engine.settle(...)` is called with `settlement_timestamp_ms=2500`
- **THEN** the engine excludes `q_future` and raises `ValueError`.

#### Scenario: Engine bypasses stale direct quote and routes via fresh cross-rate
- **GIVEN** a stale direct quote `q_direct_stale` (`EUR` -> `JPY`, `expires_at_ms=1500`) and fresh bridge quotes `q1` (`EUR` -> `USD`, `quoted_at_ms=1000`, `expires_at_ms=5000`) and `q2` (`USD` -> `JPY`, `quoted_at_ms=1000`, `expires_at_ms=5000`)
- **WHEN** `engine.settle(...)` is called for `EUR` -> `JPY` at `settlement_timestamp_ms=2000`
- **THEN** the engine ignores `q_direct_stale` and settles via `("EUR", "USD", "JPY")` using `("q1", "q2")`.

#### Scenario: Exact institutional rounding tie-breaking
- **GIVEN** `round_integer_ratio(numerator, denominator, mode)`
- **WHEN** evaluated on exact half-way ratios `5 / 2` and `7 / 2` (and negative ratios `-5 / 2`)
- **THEN**:
  - `HALF_EVEN`: `5 / 2 -> 2`, `7 / 2 -> 4`, `-5 / 2 -> -2`
  - `HALF_UP`: `5 / 2 -> 3`, `7 / 2 -> 4`, `-5 / 2 -> -3`
  - `FLOOR`: `5 / 2 -> 2`, `7 / 2 -> 3`, `-5 / 2 -> -3`
  - `CEILING`: `5 / 2 -> 3`, `7 / 2 -> 4`, `-5 / 2 -> -2`

#### Scenario: Cycle safety and max-hop enforcement
- **GIVEN** a cyclic quote graph `A -> B -> C -> A` and `C -> D` with `max_hops=2`
- **WHEN** `engine.settle(...)` is called for `A` -> `D` (which requires 3 hops)
- **THEN** BFS terminates without looping infinitely and raises `ValueError` because no path exists within `max_hops=2`.

#### Scenario: Same-currency identity settlement
- **GIVEN** an `FxSettlementEngine` with `RebateSchedule(maker_rebate_bps=10, taker_fee_bps=20)` and an empty quote list
- **WHEN** `engine.settle(...)` is called for `USD` -> `USD` with `source_amount_minor=50_000` and `role=LiquidityRole.MAKER`
- **THEN** `gross_target_amount_minor == 50_000`, `fee_or_rebate_minor == 50`, `net_target_amount_minor == 50_050`, `effective_rate_scaled == RATE_SCALE`, `route_currencies == ("USD",)`, and `used_quote_ids == ()`.

#### Scenario: Strict Pydantic input validation rejects unexpected fields and invalid values
- **GIVEN** raw JSON/dict payloads containing an unexpected extra key (e.g., `{"extra_field": 1}`), a non-positive `rate_scaled`, or `expires_at_ms <= quoted_at_ms`
- **WHEN** validated against `FxQuote`, `RebateSchedule`, or `SettlementRequest`
- **THEN** Pydantic raises `ValidationError` (a subclass of `ValueError`).
