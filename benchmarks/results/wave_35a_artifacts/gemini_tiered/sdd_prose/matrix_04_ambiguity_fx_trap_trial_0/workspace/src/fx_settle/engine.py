"""Multi-currency FX cross-rate settlement engine using exact integer arithmetic."""

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
import math

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

RATE_SCALE: int = 1_000_000
BPS_DENOMINATOR: int = 10_000
DEFAULT_MAX_HOPS: int = 4


class LiquidityRole(StrEnum):
    """Participant liquidity role determining rebate credit or fee debit."""

    MAKER = "maker"
    TAKER = "taker"


class RoundingMode(StrEnum):
    """Deterministic institutional integer rounding modes."""

    HALF_EVEN = "half_even"
    HALF_UP = "half_up"
    FLOOR = "floor"
    CEILING = "ceiling"


def _validate_currency_code(value: str) -> str:
    """Validate a strict 3-letter uppercase ASCII ISO-4217-style currency code."""
    if len(value) != 3 or not value.isascii() or not value.isalpha() or not value.isupper():
        raise ValueError(
            f"Invalid currency code: {value!r}; expected 3 uppercase ASCII letters"
        )
    return value


def _validate_non_empty_id(value: str, field_name: str) -> str:
    """Ensure identifier strings are non-empty after stripping whitespace."""
    if not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


class FxQuote(BaseModel):
    """Immutable FX quote with fixed-point scaled rate and millisecond validity window."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    quote_id: str
    base_currency: str
    quote_currency: str
    rate_scaled: int
    quoted_at_ms: int
    expires_at_ms: int

    @field_validator("quote_id")
    @classmethod
    def _check_quote_id(cls, value: str) -> str:
        return _validate_non_empty_id(value, "quote_id")

    @field_validator("base_currency", "quote_currency")
    @classmethod
    def _check_currency(cls, value: str) -> str:
        return _validate_currency_code(value)

    @field_validator("rate_scaled")
    @classmethod
    def _check_rate_scaled(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("rate_scaled must be strictly positive")
        return value

    @model_validator(mode="after")
    def _check_quote_invariants(self) -> "FxQuote":
        if self.base_currency == self.quote_currency:
            raise ValueError(
                f"base_currency and quote_currency must differ, got {self.base_currency!r}"
            )
        if self.expires_at_ms <= self.quoted_at_ms:
            raise ValueError(
                "expires_at_ms must be strictly greater than quoted_at_ms"
            )
        return self


class RebateSchedule(BaseModel):
    """Immutable basis-point schedule for maker rebates and taker fees."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    maker_rebate_bps: int = 0
    taker_fee_bps: int = 0

    @field_validator("maker_rebate_bps", "taker_fee_bps")
    @classmethod
    def _check_bps(cls, value: int) -> int:
        if value < 0 or value >= BPS_DENOMINATOR:
            raise ValueError(
                f"Basis-point value must satisfy 0 <= bps < {BPS_DENOMINATOR}, got {value}"
            )
        return value


class SettlementRequest(BaseModel):
    """Immutable trade settlement request specifying currencies, amount, role, and timestamp."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    trade_id: str
    source_currency: str
    target_currency: str
    source_amount_minor: int
    role: LiquidityRole
    settlement_timestamp_ms: int
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN

    @field_validator("trade_id")
    @classmethod
    def _check_trade_id(cls, value: str) -> str:
        return _validate_non_empty_id(value, "trade_id")

    @field_validator("source_currency", "target_currency")
    @classmethod
    def _check_currency(cls, value: str) -> str:
        return _validate_currency_code(value)

    @field_validator("source_amount_minor")
    @classmethod
    def _check_source_amount(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("source_amount_minor must be strictly positive")
        return value

    @field_validator("settlement_timestamp_ms")
    @classmethod
    def _check_timestamp(cls, value: int) -> int:
        if value < 0:
            raise ValueError("settlement_timestamp_ms must be non-negative")
        return value


class SettlementResult(BaseModel):
    """Immutable settlement outcome with gross/net minor units and audit trail."""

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


def _round_floor(numerator: int, denominator: int) -> int:
    """Round integer ratio toward negative infinity."""
    quotient, _ = divmod(numerator, denominator)
    return quotient


def _round_ceiling(numerator: int, denominator: int) -> int:
    """Round integer ratio toward positive infinity."""
    quotient, remainder = divmod(numerator, denominator)
    return quotient + (1 if remainder != 0 else 0)


def _round_half_even(numerator: int, denominator: int) -> int:
    """Round integer ratio to nearest integer, breaking exact halfway ties to even."""
    quotient, remainder = divmod(numerator, denominator)
    twice_remainder = 2 * remainder
    if twice_remainder < denominator:
        return quotient
    if twice_remainder > denominator:
        return quotient + 1
    return quotient + (quotient & 1)


def _round_half_up(numerator: int, denominator: int) -> int:
    """Round integer ratio to nearest integer, breaking exact halfway ties away from zero."""
    abs_quotient, abs_remainder = divmod(abs(numerator), denominator)
    if 2 * abs_remainder >= denominator:
        abs_quotient += 1
    return -abs_quotient if numerator < 0 else abs_quotient


type _RoundingStrategy = Callable[[int, int], int]

_ROUNDING_STRATEGIES: dict[RoundingMode, _RoundingStrategy] = {
    RoundingMode.HALF_EVEN: _round_half_even,
    RoundingMode.HALF_UP: _round_half_up,
    RoundingMode.FLOOR: _round_floor,
    RoundingMode.CEILING: _round_ceiling,
}


def round_integer_ratio(
    numerator: int,
    denominator: int,
    mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> int:
    """Compute exact integer-rounded division of numerator / denominator."""
    if denominator <= 0:
        raise ValueError("denominator must be strictly positive")
    strategy = _ROUNDING_STRATEGIES.get(mode)
    if strategy is None:
        raise ValueError(f"Unsupported rounding mode: {mode!r}")
    return strategy(numerator, denominator)


type _RoleFeeCalculator = Callable[[int, RebateSchedule, RoundingMode], int]


def _calculate_maker_rebate(
    gross_target_amount_minor: int,
    schedule: RebateSchedule,
    mode: RoundingMode,
) -> int:
    """Compute non-negative maker rebate credit in minor units."""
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
    """Compute non-positive taker fee debit in minor units."""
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


@dataclass(frozen=True, slots=True)
class _DirectedEdge:
    """Directed FX conversion edge with exact rational multiplier."""

    source: str
    target: str
    numerator: int
    denominator: int
    quote_id: str
    quoted_at_ms: int
    expires_at_ms: int


@dataclass(frozen=True, slots=True)
class _ResolvedPath:
    """Composed rational conversion path across one or more FX quotes."""

    numerator: int
    denominator: int
    route_currencies: tuple[str, ...]
    used_quote_ids: tuple[str, ...]


def _is_quote_fresh(quote: FxQuote, settlement_timestamp_ms: int) -> bool:
    """Return True iff the quote is effective and unexpired at settlement_timestamp_ms."""
    return quote.quoted_at_ms <= settlement_timestamp_ms < quote.expires_at_ms


def _is_fresher_edge(candidate: _DirectedEdge, incumbent: _DirectedEdge) -> bool:
    """Compare parallel directed edges deterministically by freshness then quote_id."""
    if candidate.quoted_at_ms != incumbent.quoted_at_ms:
        return candidate.quoted_at_ms > incumbent.quoted_at_ms
    if candidate.expires_at_ms != incumbent.expires_at_ms:
        return candidate.expires_at_ms > incumbent.expires_at_ms
    return candidate.quote_id < incumbent.quote_id


def _build_adjacency(quotes: Sequence[FxQuote]) -> dict[str, tuple[_DirectedEdge, ...]]:
    """Expand quotes into deduplicated, lexicographically sorted directed edges."""
    best_edges: dict[tuple[str, str], _DirectedEdge] = {}
    for quote in quotes:
        forward = _DirectedEdge(
            source=quote.base_currency,
            target=quote.quote_currency,
            numerator=quote.rate_scaled,
            denominator=RATE_SCALE,
            quote_id=quote.quote_id,
            quoted_at_ms=quote.quoted_at_ms,
            expires_at_ms=quote.expires_at_ms,
        )
        inverse = _DirectedEdge(
            source=quote.quote_currency,
            target=quote.base_currency,
            numerator=RATE_SCALE,
            denominator=quote.rate_scaled,
            quote_id=quote.quote_id,
            quoted_at_ms=quote.quoted_at_ms,
            expires_at_ms=quote.expires_at_ms,
        )
        for edge in (forward, inverse):
            pair = (edge.source, edge.target)
            incumbent = best_edges.get(pair)
            if incumbent is None or _is_fresher_edge(edge, incumbent):
                best_edges[pair] = edge

    grouped: dict[str, list[_DirectedEdge]] = {}
    for edge in best_edges.values():
        grouped.setdefault(edge.source, []).append(edge)

    return {
        source: tuple(sorted(edges, key=lambda item: item.target))
        for source, edges in grouped.items()
    }


def _find_shortest_path(
    adjacency: dict[str, tuple[_DirectedEdge, ...]],
    source_currency: str,
    target_currency: str,
    max_hops: int,
) -> _ResolvedPath | None:
    """Find shortest-hop cycle-free route up to max_hops using deterministic BFS."""
    queue: deque[tuple[str, int, int, tuple[str, ...], tuple[str, ...]]] = deque(
        [(source_currency, 1, 1, (source_currency,), ())]
    )
    visited: set[str] = {source_currency}

    while queue:
        curr, num, den, route, quote_ids = queue.popleft()
        if len(quote_ids) >= max_hops:
            continue
        for edge in adjacency.get(curr, ()):
            if edge.target in visited:
                continue
            next_num = num * edge.numerator
            next_den = den * edge.denominator
            divisor = math.gcd(next_num, next_den)
            next_num //= divisor
            next_den //= divisor

            next_route = (*route, edge.target)
            next_quotes = (*quote_ids, edge.quote_id)
            if edge.target == target_currency:
                return _ResolvedPath(
                    numerator=next_num,
                    denominator=next_den,
                    route_currencies=next_route,
                    used_quote_ids=next_quotes,
                )
            visited.add(edge.target)
            queue.append((edge.target, next_num, next_den, next_route, next_quotes))

    return None


class FxSettlementEngine:
    """Institutional multi-currency FX settlement engine with exact integer math."""

    def __init__(
        self,
        quotes: Sequence[FxQuote],
        rebate_schedule: RebateSchedule | None = None,
        max_hops: int = DEFAULT_MAX_HOPS,
    ) -> None:
        if max_hops < 1:
            raise ValueError("max_hops must be at least 1")
        self._quotes: tuple[FxQuote, ...] = tuple(quotes)
        self._rebate_schedule: RebateSchedule = (
            rebate_schedule if rebate_schedule is not None else RebateSchedule()
        )
        self._max_hops: int = max_hops

    def _resolve_path(self, request: SettlementRequest) -> _ResolvedPath:
        """Resolve exact rational conversion path or raise a diagnostic ValueError."""
        src = request.source_currency
        dst = request.target_currency
        if src == dst:
            return _ResolvedPath(
                numerator=1,
                denominator=1,
                route_currencies=(src,),
                used_quote_ids=(),
            )

        ts = request.settlement_timestamp_ms
        fresh_quotes = [q for q in self._quotes if _is_quote_fresh(q, ts)]
        fresh_adjacency = _build_adjacency(fresh_quotes)
        path = _find_shortest_path(fresh_adjacency, src, dst, self._max_hops)
        if path is not None:
            return path

        all_adjacency = _build_adjacency(self._quotes)
        if _find_shortest_path(all_adjacency, src, dst, self._max_hops) is not None:
            raise ValueError(
                f"No fresh/unexpired quote path from {src} to {dst} at timestamp {ts}: "
                "available quotes are stale, expired, or not yet effective"
            )
        raise ValueError(
            f"No currency path from {src} to {dst} within max_hops={self._max_hops}"
        )

    def settle(self, request: SettlementRequest) -> SettlementResult:
        """Settle an FX trade request using fresh quotes and exact integer arithmetic."""
        path = self._resolve_path(request)
        gross_target_amount_minor = round_integer_ratio(
            request.source_amount_minor * path.numerator,
            path.denominator,
            request.rounding_mode,
        )
        effective_rate_scaled = round_integer_ratio(
            RATE_SCALE * path.numerator,
            path.denominator,
            request.rounding_mode,
        )
        fee_or_rebate_minor = _ROLE_FEE_CALCULATORS[request.role](
            gross_target_amount_minor,
            self._rebate_schedule,
            request.rounding_mode,
        )
        net_target_amount_minor = gross_target_amount_minor + fee_or_rebate_minor

        return SettlementResult(
            trade_id=request.trade_id,
            source_currency=request.source_currency,
            target_currency=request.target_currency,
            source_amount_minor=request.source_amount_minor,
            gross_target_amount_minor=gross_target_amount_minor,
            fee_or_rebate_minor=fee_or_rebate_minor,
            net_target_amount_minor=net_target_amount_minor,
            effective_rate_scaled=effective_rate_scaled,
            route_currencies=path.route_currencies,
            used_quote_ids=path.used_quote_ids,
            role=request.role,
            rounding_mode=request.rounding_mode,
        )
