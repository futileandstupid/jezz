# Design Document: Multi-Currency FX Cross-Rate Settlement Engine (`src/fx_settle/engine.py`)

## 1. Architectural Overview & Module Layout

This document specifies the software architecture, exact public interfaces, core algorithms, and error-handling behavior for the institutional multi-currency FX cross-rate settlement engine defined in `spec.md`.

### Package Structure

```text
src/
└── fx_settle/
    ├── __init__.py        # Re-exports public constants, enums, models, functions, and FxSettlementEngine
    └── engine.py          # Authoritative settlement engine implementation
tests/
└── test_engine.py         # Pytest unit test suite covering all requirements and edge cases
```

### Architectural Principles

1. **Strict Type Safety & Immutability**: Targets Python 3.14 with explicit type annotations on every public and internal symbol. All structured inputs and outputs are immutable `pydantic.BaseModel` classes configured with `ConfigDict(extra="forbid", frozen=True)`, and categorical discriminators use `enum.StrEnum`.
2. **Zero Floating-Point Arithmetic**: Every monetary minor unit, scaled FX rate (`RATE_SCALE = 1_000_000`), basis-point fee/rebate (`BPS_DENOMINATOR = 10_000`), rational path composition, and rounding operation executes exclusively in Python `int` arithmetic.
3. **Single-Pass Exact Rational Composition**: Multi-hop routes compose exact integer rational factors `(numerator, denominator)` across hops (reducing via `math.gcd` at each hop to bound integer bit-width without loss of precision) and apply `round_integer_ratio` once at final conversion to eliminate intermediate rounding drift.
4. **Cohesion & Table-Driven Dispatch**: Rounding modes (`RoundingMode`) and liquidity-role fee/rebate semantics (`LiquidityRole`) are dispatched via immutable lookup tables (`dict`) rather than `if/elif` chains. Internal graph structures are lightweight frozen dataclasses with `slots=True`.
5. **Bounded Deterministic Execution**: Cross-rate discovery uses a deterministic breadth-first search (BFS) with lexicographically ordered neighbors, cycle protection, and strict `max_hops` pruning, ensuring O(V + E) worst-case traversal time.

---

## 2. Exact Public Type, Enum, Model & Function Definitions

All public symbols reside in `src/fx_settle/engine.py` (and are re-exported from `src/fx_settle/__init__.py`).

### 2.1 Constants

```python
RATE_SCALE: int = 1_000_000
BPS_DENOMINATOR: int = 10_000
DEFAULT_MAX_HOPS: int = 4
```

### 2.2 Enumerations

```python
from enum import StrEnum


class LiquidityRole(StrEnum):
    MAKER = "maker"
    TAKER = "taker"


class RoundingMode(StrEnum):
    HALF_EVEN = "half_even"
    HALF_UP = "half_up"
    FLOOR = "floor"
    CEILING = "ceiling"
```

### 2.3 Pydantic Data Models

All models set `model_config = ConfigDict(extra="forbid", frozen=True)`.

```python
from pydantic import BaseModel, ConfigDict, field_validator, model_validator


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
```

### 2.4 Public Function & Engine Class Signatures

```python
from collections.abc import Sequence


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

### 2.5 Internal Supporting Data Structures

Kept private to `src/fx_settle/engine.py` to maintain a minimal public surface and clear separation of concerns:

```python
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class _DirectedEdge:
    source: str
    target: str
    numerator: int
    denominator: int
    quote_id: str
    quoted_at_ms: int
    expires_at_ms: int


@dataclass(frozen=True, slots=True)
class _ResolvedPath:
    numerator: int
    denominator: int
    route_currencies: tuple[str, ...]
    used_quote_ids: tuple[str, ...]
```

---

## 3. Validation Rules & Invariants

### 3.1 Currency Code Validation Helper

A shared helper `_validate_currency_code(value: str) -> str` enforces strict 3-letter uppercase ASCII ISO-4217-style codes:
- Must satisfy `len(value) == 3 and value.isascii() and value.isalpha() and value.isupper()`.
- Raises `ValueError(f"Invalid currency code: {value!r}; expected 3 uppercase ASCII letters")` otherwise.

### 3.2 Model-Specific Validators

| Model / Class | Field / Invariant | Rule | Exception |
|---|---|---|---|
| `FxQuote` | `extra` fields | Forbidden (`extra="forbid"`) | `ValidationError` (`ValueError`) |
| `FxQuote` | `quote_id` | Non-empty string (`len(quote_id.strip()) > 0`) | `ValidationError` (`ValueError`) |
| `FxQuote` | `base_currency`, `quote_currency` | Valid 3-letter uppercase ASCII currency code | `ValidationError` (`ValueError`) |
| `FxQuote` | `base_currency != quote_currency` | Cross-field model validator rejects identical currencies | `ValidationError` (`ValueError`) |
| `FxQuote` | `rate_scaled` | Strictly positive (`rate_scaled > 0`) | `ValidationError` (`ValueError`) |
| `FxQuote` | `expires_at_ms > quoted_at_ms` | Cross-field model validator enforces positive validity window | `ValidationError` (`ValueError`) |
| `RebateSchedule` | `extra` fields | Forbidden (`extra="forbid"`) | `ValidationError` (`ValueError`) |
| `RebateSchedule` | `maker_rebate_bps` | `0 <= maker_rebate_bps < BPS_DENOMINATOR` | `ValidationError` (`ValueError`) |
| `RebateSchedule` | `taker_fee_bps` | `0 <= taker_fee_bps < BPS_DENOMINATOR` | `ValidationError` (`ValueError`) |
| `SettlementRequest` | `extra` fields | Forbidden (`extra="forbid"`) | `ValidationError` (`ValueError`) |
| `SettlementRequest` | `trade_id` | Non-empty string (`len(trade_id.strip()) > 0`) | `ValidationError` (`ValueError`) |
| `SettlementRequest` | `source_currency`, `target_currency` | Valid 3-letter uppercase ASCII currency code | `ValidationError` (`ValueError`) |
| `SettlementRequest` | `source_amount_minor` | Strictly positive (`source_amount_minor > 0`) | `ValidationError` (`ValueError`) |
| `SettlementRequest` | `settlement_timestamp_ms` | Non-negative (`settlement_timestamp_ms >= 0`) | `ValidationError` (`ValueError`) |
| `FxSettlementEngine.__init__` | `max_hops` | `max_hops >= 1` | `ValueError` |
| `round_integer_ratio` | `denominator` | `denominator > 0` | `ValueError` |

> Note: Because `pydantic.ValidationError` inherits from `ValueError`, all Pydantic validation failures satisfy the specification's `ValueError` contract.

---

## 4. Core Algorithms & Control Flow

### 4.1 Exact Integer Rounding (`round_integer_ratio`)

All rounding modes operate strictly on `(numerator: int, denominator: int)` with `denominator > 0` using Python's exact arbitrary-precision `divmod`:

1. **`_round_floor(numerator: int, denominator: int) -> int`** (toward negative infinity):
   - `quotient, _ = divmod(numerator, denominator)`
   - Return `quotient`.
   - Python's floor division already rounds toward negative infinity for both positive and negative numerators (e.g., `divmod(-5, 2) == (-3, 1)` -> `-3`).

2. **`_round_ceiling(numerator: int, denominator: int) -> int`** (toward positive infinity):
   - `quotient, remainder = divmod(numerator, denominator)`
   - Return `quotient + (1 if remainder != 0 else 0)`.
   - Examples: `5/2 -> 3`, `-5/2 -> -2`, `-4/2 -> -2`.

3. **`_round_half_even(numerator: int, denominator: int) -> int`** (nearest integer, exact halfway ties to even):
   - `quotient, remainder = divmod(numerator, denominator)`
   - `twice_remainder = 2 * remainder`
   - If `twice_remainder < denominator`: return `quotient`
   - If `twice_remainder > denominator`: return `quotient + 1`
   - Exact tie (`twice_remainder == denominator`): return `quotient + (quotient & 1)` (if `quotient` is even, keep `quotient`; if odd, increment to the adjacent even integer `quotient + 1`).
   - Examples: `5/2 -> 2`, `7/2 -> 4`, `-5/2 -> -2`, `-7/2 -> -4`.

4. **`_round_half_up(numerator: int, denominator: int) -> int`** (nearest integer, exact halfway ties away from zero):
   - `abs_quotient, abs_remainder = divmod(abs(numerator), denominator)`
   - If `2 * abs_remainder >= denominator`: `abs_quotient += 1`
   - Return `-abs_quotient if numerator < 0 else abs_quotient`.
   - Examples: `5/2 -> 3`, `7/2 -> 4`, `-5/2 -> -3`, `-7/2 -> -4`.

#### Strategy Lookup Table

```python
type _RoundingStrategy = Callable[[int, int], int]

_ROUNDING_STRATEGIES: dict[RoundingMode, _RoundingStrategy] = {
    RoundingMode.HALF_EVEN: _round_half_even,
    RoundingMode.HALF_UP: _round_half_up,
    RoundingMode.FLOOR: _round_floor,
    RoundingMode.CEILING: _round_ceiling,
}
```

`round_integer_ratio` validates `denominator > 0`, looks up `strategy = _ROUNDING_STRATEGIES.get(mode)` (raising `ValueError` if an unsupported mode is passed), and returns `strategy(numerator, denominator)`.

---

### 4.2 Quote Freshness Filtering & Directed Graph Construction

`FxSettlementEngine.__init__` stores:
- `self._quotes: tuple[FxQuote, ...] = tuple(quotes)` (defensive immutable copy)
- `self._rebate_schedule: RebateSchedule = rebate_schedule if rebate_schedule is not None else RebateSchedule()`
- `self._max_hops: int = max_hops` (validated `>= 1`)

For a settlement request at `ts = request.settlement_timestamp_ms`:

1. **Freshness Predicate**:
   ```python
   def _is_quote_fresh(quote: FxQuote, settlement_timestamp_ms: int) -> bool:
       return quote.quoted_at_ms <= settlement_timestamp_ms < quote.expires_at_ms
   ```
   - Quotes with `ts >= quote.expires_at_ms` are expired/stale.
   - Quotes with `ts < quote.quoted_at_ms` are not-yet-effective.

2. **Bidirectional Edge Expansion**:
   Each quote produces two candidate `_DirectedEdge` records:
   - **Forward**: `source=quote.base_currency`, `target=quote.quote_currency`, `numerator=quote.rate_scaled`, `denominator=RATE_SCALE`.
   - **Inverse**: `source=quote.quote_currency`, `target=quote.base_currency`, `numerator=RATE_SCALE`, `denominator=quote.rate_scaled`.

3. **Deterministic Edge Deduplication (REQ-019)**:
   When multiple fresh quotes map to the same directed pair `(source, target)`, select the single freshest edge using `_is_fresher_edge(candidate: _DirectedEdge, incumbent: _DirectedEdge) -> bool`:
   - Higher `quoted_at_ms` wins;
   - On tie, higher `expires_at_ms` wins;
   - On tie, lexicographically smaller `quote_id` wins.

4. **Deterministic Adjacency Construction**:
   Build `dict[str, tuple[_DirectedEdge, ...]]` where each source currency's outgoing edges are sorted lexicographically by `edge.target`.

---

### 4.3 Bounded Breadth-First Cross-Rate Routing & Exact Rational Composition

#### Same-Currency Fast Path (REQ-017)

If `request.source_currency == request.target_currency`:
- Return `_ResolvedPath(numerator=1, denominator=1, route_currencies=(request.source_currency,), used_quote_ids=())` directly without consulting the quote book.
- `gross_target_amount_minor == request.source_amount_minor` and `effective_rate_scaled == RATE_SCALE`.
- Maker rebates or taker fees are still applied normally.

#### Multi-Hop BFS Algorithm (REQ-018, REQ-020)

Given `adjacency: dict[str, tuple[_DirectedEdge, ...]]`, `source_currency`, `target_currency`, and `max_hops`:

1. Initialize a `collections.deque` with initial state:
   `(currency=source_currency, numerator=1, denominator=1, route=(source_currency,), quote_ids=())`.
2. Maintain `visited: set[str] = {source_currency}`.
   - *Correctness & Cycle-Safety Rationale*: Because every hop has uniform unit cost (1 hop) and outgoing edges are sorted lexicographically by `edge.target`, the first time BFS reaches any currency `c`, it has reached `c` in the minimum possible hop count and via the lexicographically earliest route of that hop length. Marking `c` visited prevents all cycles and guarantees O(V + E) time/space complexity even on dense cyclic graphs.
3. Loop while the queue is non-empty:
   - Pop `(curr, num, den, route, quote_ids)` from the left.
   - Compute `hops = len(quote_ids)`. If `hops >= self._max_hops`, continue (prune paths that would exceed `max_hops`).
   - For each `edge` in `adjacency.get(curr, ())`:
     - If `edge.target in visited`, skip.
     - Compose exact rational product and reduce by GCD:
       ```python
       next_num = num * edge.numerator
       next_den = den * edge.denominator
       divisor = math.gcd(next_num, next_den)
       next_num //= divisor
       next_den //= divisor
       ```
     - Build `next_route = (*route, edge.target)` and `next_quotes = (*quote_ids, edge.quote_id)`.
     - If `edge.target == target_currency`:
       Return `_ResolvedPath(numerator=next_num, denominator=next_den, route_currencies=next_route, used_quote_ids=next_quotes)`.
     - Mark `visited.add(edge.target)` and append `(edge.target, next_num, next_den, next_route, next_quotes)` to the queue.
4. If the queue empties without reaching `target_currency`, return `None`.

#### Single Final Rounding (REQ-021, REQ-022)

Once `_ResolvedPath` is obtained:
- `gross_target_amount_minor = round_integer_ratio(request.source_amount_minor * path.numerator, path.denominator, request.rounding_mode)`
- `effective_rate_scaled = round_integer_ratio(RATE_SCALE * path.numerator, path.denominator, request.rounding_mode)`

---

### 4.4 Maker Rebate & Taker Fee Application

Fee/rebate calculation uses a lookup table keyed by `LiquidityRole` (avoiding `if/elif` branching):

```python
type _RoleFeeCalculator = Callable[[int, RebateSchedule, RoundingMode], int]


def _calculate_maker_rebate(
    gross_target_amount_minor: int,
    schedule: RebateSchedule,
    mode: RoundingMode,
) -> int:
    return round_integer_ratio(
        gross_target_amount_minor * schedule.maker_rebate_bps,
        BPS_DENOMINATOR,
        mode,
    )


def _calculate_taker_fee(
    gross_target_amount_minor: int,
    schedule: RebateSchedule,
    mode: RoundingMode,
) -> int:
    fee_minor = round_integer_ratio(
        gross_target_amount_minor * schedule.taker_fee_bps,
        BPS_DENOMINATOR,
        mode,
    )
    return -fee_minor


_ROLE_FEE_CALCULATORS: dict[LiquidityRole, _RoleFeeCalculator] = {
    LiquidityRole.MAKER: _calculate_maker_rebate,
    LiquidityRole.TAKER: _calculate_taker_fee,
}
```

Then:
- `fee_or_rebate_minor = _ROLE_FEE_CALCULATORS[request.role](gross_target_amount_minor, self._rebate_schedule, request.rounding_mode)`
- `net_target_amount_minor = gross_target_amount_minor + fee_or_rebate_minor`

This structurally guarantees the conservation identity `net_target_amount_minor == gross_target_amount_minor + fee_or_rebate_minor` (REQ-025).

---

## 5. Error-Handling & Diagnostic Behavior

All domain errors raise descriptive `ValueError` (or its Pydantic subclass `ValidationError`). No exceptions are ever silently caught.

### Route-Failure Diagnostic Classification (REQ-016)

When BFS on the **fresh-quote** adjacency graph returns `None`, `FxSettlementEngine.settle` runs a secondary diagnostic BFS on the **all-quotes** adjacency graph (ignoring timestamps, still bounded by `self._max_hops`):

| Diagnostic Outcome | Exception & Message Pattern |
|---|---|
| A route exists in the all-quotes graph within `max_hops` | `ValueError(f"No fresh/unexpired quote path from {src} to {dst} at timestamp {ts}: available quotes are stale, expired, or not yet effective")` |
| No route exists in the all-quotes graph within `max_hops` | `ValueError(f"No currency path from {src} to {dst} within max_hops={self._max_hops}")` |

### Summary of All Error Paths

- **Malformed / extra fields in models**: Rejected by Pydantic `extra="forbid"` (`ValidationError`).
- **Invalid currency codes / identical pair / non-positive rates or amounts / invalid timestamps / out-of-range bps**: Rejected by field and model validators (`ValidationError`).
- **`FxSettlementEngine(..., max_hops < 1)`**: Raises `ValueError("max_hops must be at least 1")`.
- **`round_integer_ratio(..., denominator <= 0)`**: Raises `ValueError("denominator must be strictly positive")`.
- **Unsupported `RoundingMode`**: Raises `ValueError(f"Unsupported rounding mode: {mode!r}")`.
- **Stale/expired/future-only routes or unreachable pairs**: Raises descriptive `ValueError` per the diagnostic table above.

---

## 6. Complexity & Performance Characteristics

Let Q be the number of loaded quotes, V the number of distinct currencies, and E <= 2Q the number of directed edges:
- **Graph construction per `settle` call**: O(Q + E log V) for freshness filtering, edge deduplication, and lexicographical neighbor sorting.
- **BFS routing**: O(V + E) time and O(V) memory, strictly bounded by `max_hops`.
- **Arithmetic**: Exact arbitrary-precision integers with per-hop `math.gcd` reduction to prevent numerator/denominator blowup on multi-hop routes.

---

## 7. Verification & Testing Strategy

`tests/test_engine.py` will verify all requirements (`REQ-001` through `REQ-025`) and every acceptance scenario:

1. **Input & Model Validation**: Extra fields rejected (`ValidationError`), invalid currency codes (lowercase, 2-letter, 4-letter, non-ASCII), identical base/quote, `rate_scaled <= 0`, `expires_at_ms <= quoted_at_ms`, `source_amount_minor <= 0`, `settlement_timestamp_ms < 0`, out-of-range `maker_rebate_bps` / `taker_fee_bps`, `max_hops < 1`, `denominator <= 0`, and model immutability (`frozen=True`).
2. **Exact Integer Rounding**: `HALF_EVEN`, `HALF_UP`, `FLOOR`, and `CEILING` across positive, negative, zero, exact-tie (`5/2`, `7/2`, `-5/2`, `-7/2`), and non-tie ratios.
3. **Direct, Inverse & Multi-Hop Settlement**: Forward quote settlement, inverse quote derivation without floating-point drift, 2-hop and 3-hop synthetic cross-rates verifying single final rounding vs. intermediate rounding drift, and lexicographical tie-breaking.
4. **Freshness & Expiration Protection**: Exact boundary `ts == quoted_at_ms` (valid), exact boundary `ts == expires_at_ms` (expired/rejected), `ts > expires_at_ms` (expired/rejected), `ts < quoted_at_ms` (not-yet-effective/rejected), stale direct quote bypassed in favor of fresh cross-rate, and freshest-quote tie-breaking (`quoted_at_ms`, then `expires_at_ms`, then lexicographical `quote_id`).
5. **Maker Rebates & Taker Fees**: Positive maker credit, negative taker debit, zero-bps schedule, rounding-mode sensitivity on fees/rebates, same-currency identity settlement with fees/rebates, and strict conservation identity `net == gross + fee_or_rebate`.
6. **Cycle Safety & Hop Limits**: Cyclic graphs (`A -> B -> C -> A`, `C -> D`) with `max_hops=2` terminating cleanly and raising `ValueError`, succeeding when `max_hops=3`.
