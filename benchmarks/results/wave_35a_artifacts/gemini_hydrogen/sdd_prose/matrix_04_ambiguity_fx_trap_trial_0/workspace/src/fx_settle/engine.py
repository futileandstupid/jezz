from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class Currency(StrEnum):
    """Supported ISO-4217 settlement currencies."""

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
    """Trade direction from the taker perspective."""

    BUY = "BUY"
    SELL = "SELL"


def _ensure_tz_aware(dt: datetime, field_name: str) -> datetime:
    """Validate that a datetime is timezone-aware."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return dt


def _ensure_non_empty_str(value: str, field_name: str) -> str:
    """Validate that a string identifier is non-empty after stripping."""
    if not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _reject_bool_or_float(value: Any, field_name: str) -> Any:
    """Reject bool and float values before Pydantic numeric coercion."""
    if isinstance(value, (bool, float)):
        raise ValueError(f"{field_name} must not be a float or bool")
    return value


class FXQuote(BaseModel):
    """Immutable FX quote with strict schema validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    quote_id: str
    base_currency: Currency
    quote_currency: Currency
    rate: Decimal
    quoted_at: datetime
    expires_at: datetime

    @field_validator("quote_id")
    @classmethod
    def _validate_quote_id(cls, value: str) -> str:
        return _ensure_non_empty_str(value, "quote_id")

    @field_validator("rate", mode="before")
    @classmethod
    def _reject_float_rate(cls, value: Any) -> Any:
        return _reject_bool_or_float(value, "rate")

    @field_validator("rate")
    @classmethod
    def _validate_rate(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= Decimal(0):
            raise ValueError("rate must be finite and strictly positive")
        return value

    @field_validator("quoted_at", "expires_at")
    @classmethod
    def _validate_timestamps(cls, value: datetime, info: Any) -> datetime:
        return _ensure_tz_aware(value, str(info.field_name))

    @model_validator(mode="after")
    def _validate_currency_pair(self) -> FXQuote:
        if self.base_currency == self.quote_currency:
            raise ValueError("base_currency and quote_currency must differ")
        return self


class SettlementRequest(BaseModel):
    """Immutable FX settlement request with strict schema validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str
    base_currency: Currency
    quote_currency: Currency
    base_amount_minor: int
    side: SettlementSide
    maker_id: str
    rebate_bps: int = 0
    settled_at: datetime

    @field_validator("request_id", "maker_id")
    @classmethod
    def _validate_identifiers(cls, value: str, info: Any) -> str:
        return _ensure_non_empty_str(value, str(info.field_name))

    @field_validator("base_amount_minor", "rebate_bps", mode="before")
    @classmethod
    def _reject_float_or_bool_ints(cls, value: Any, info: Any) -> Any:
        return _reject_bool_or_float(value, str(info.field_name))

    @field_validator("base_amount_minor")
    @classmethod
    def _validate_base_amount(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("base_amount_minor must be strictly positive")
        return value

    @field_validator("rebate_bps")
    @classmethod
    def _validate_rebate_bps(cls, value: int) -> int:
        if value < 0 or value > 10_000:
            raise ValueError("rebate_bps must be between 0 and 10_000")
        return value

    @field_validator("settled_at")
    @classmethod
    def _validate_settled_at(cls, value: datetime) -> datetime:
        return _ensure_tz_aware(value, "settled_at")

    @model_validator(mode="after")
    def _validate_currencies(self) -> SettlementRequest:
        if self.base_currency == self.quote_currency:
            raise ValueError("base_currency and quote_currency must differ")
        return self


class SettlementLeg(BaseModel):
    """Single execution leg in a direct or triangulated FX settlement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    quote_id: str
    base_currency: Currency
    quote_currency: Currency
    inverted: bool
    effective_rate: Decimal
    input_minor: int
    output_minor: int


class SettlementResult(BaseModel):
    """Final settled amounts, maker rebate, and leg breakdown."""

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


def _round_half_even_fraction(value: Fraction) -> int:
    """Round an exact Fraction to an integer using institutional ROUND_HALF_EVEN."""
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
    return quotient + (quotient & 1)


def _convert_leg_minor(
    quote: FXQuote,
    inverted: bool,
    input_minor: int,
) -> tuple[SettlementLeg, int]:
    """Convert input minor units across a single quote leg with exact integer rounding."""
    if inverted:
        leg_base = quote.quote_currency
        leg_quote = quote.base_currency
        exact_rate = Fraction(1, 1) / Fraction(quote.rate)
        effective_rate = Decimal(1) / quote.rate
    else:
        leg_base = quote.base_currency
        leg_quote = quote.quote_currency
        exact_rate = Fraction(quote.rate)
        effective_rate = quote.rate

    d_in = CURRENCY_DECIMALS[leg_base]
    d_out = CURRENCY_DECIMALS[leg_quote]
    exact_output = Fraction(input_minor) * exact_rate * Fraction(10**d_out, 10**d_in)
    output_minor = _round_half_even_fraction(exact_output)

    leg = SettlementLeg(
        quote_id=quote.quote_id,
        base_currency=leg_base,
        quote_currency=leg_quote,
        inverted=inverted,
        effective_rate=effective_rate,
        input_minor=input_minor,
        output_minor=output_minor,
    )
    return leg, output_minor


class FXSettlementEngine:
    """Multi-currency FX cross-rate settlement engine with stale-quote protection."""

    def __init__(
        self,
        quotes: Sequence[FXQuote],
        *,
        max_quote_age_seconds: int = 30,
        pivot_currency: Currency = Currency.USD,
    ) -> None:
        if isinstance(max_quote_age_seconds, bool) or max_quote_age_seconds < 0:
            raise ValueError("max_quote_age_seconds must be a non-negative integer")
        self._max_quote_age = timedelta(seconds=max_quote_age_seconds)
        self._pivot_currency = pivot_currency
        self._quotes_by_pair: dict[tuple[Currency, Currency], list[FXQuote]] = {}
        for quote in quotes:
            pair = (quote.base_currency, quote.quote_currency)
            self._quotes_by_pair.setdefault(pair, []).append(quote)

    def _classify_quote(self, quote: FXQuote, as_of: datetime) -> str | None:
        """Return rejection reason if quote is unusable at as_of, or None if valid."""
        if quote.expires_at < quote.quoted_at:
            return "invalid_window"
        if quote.quoted_at > as_of:
            return "future_dated"
        if as_of > quote.expires_at:
            return "expired"
        if (as_of - quote.quoted_at) > self._max_quote_age:
            return "stale"
        return None

    @staticmethod
    def _select_best_quote(valid_quotes: Sequence[FXQuote]) -> FXQuote:
        """Select the most recently quoted quote, breaking ties by quote_id ascending."""
        latest_ts = max(q.quoted_at for q in valid_quotes)
        return min(
            (q for q in valid_quotes if q.quoted_at == latest_ts),
            key=lambda q: q.quote_id,
        )

    def _find_valid_directed_quote(
        self,
        base: Currency,
        quote: Currency,
        as_of: datetime,
    ) -> tuple[FXQuote | None, list[str]]:
        candidates = self._quotes_by_pair.get((base, quote), [])
        if not candidates:
            return None, [f"{base.value}/{quote.value}: missing"]
        valid: list[FXQuote] = []
        reasons: list[str] = []
        for candidate in candidates:
            reason = self._classify_quote(candidate, as_of)
            if reason is None:
                valid.append(candidate)
            else:
                reasons.append(f"{base.value}/{quote.value}({candidate.quote_id}): {reason}")
        if valid:
            return self._select_best_quote(valid), []
        return None, reasons

    def _resolve_single_hop(
        self,
        base: Currency,
        quote: Currency,
        as_of: datetime,
    ) -> tuple[tuple[FXQuote, bool] | None, list[str]]:
        direct, direct_reasons = self._find_valid_directed_quote(base, quote, as_of)
        if direct is not None:
            return (direct, False), []
        inverse, inverse_reasons = self._find_valid_directed_quote(quote, base, as_of)
        if inverse is not None:
            return (inverse, True), []
        return None, direct_reasons + inverse_reasons

    def resolve_cross_rate_path(
        self,
        base: Currency,
        quote: Currency,
        as_of: datetime,
    ) -> list[tuple[FXQuote, bool]]:
        """Resolve a valid direct, inverse, or 2-leg pivot path as of the given time."""
        _ensure_tz_aware(as_of, "as_of")
        if base == quote:
            raise ValueError("base and quote currencies must differ")

        direct_or_inverse, single_hop_reasons = self._resolve_single_hop(base, quote, as_of)
        if direct_or_inverse is not None:
            return [direct_or_inverse]

        all_reasons = list(single_hop_reasons)
        pivot = self._pivot_currency
        if pivot != base and pivot != quote:
            leg1, leg1_reasons = self._resolve_single_hop(base, pivot, as_of)
            leg2, leg2_reasons = self._resolve_single_hop(pivot, quote, as_of)
            if leg1 is not None and leg2 is not None:
                return [leg1, leg2]
            all_reasons.extend(leg1_reasons)
            all_reasons.extend(leg2_reasons)

        diagnostics = "; ".join(all_reasons) if all_reasons else "no quotes available"
        raise ValueError(
            f"No valid FX path from {base.value} to {quote.value} at {as_of.isoformat()}: "
            f"{diagnostics}"
        )

    def settle(self, request: SettlementRequest) -> SettlementResult:
        """Settle an FX request using exact minor-unit arithmetic and maker rebates."""
        path = self.resolve_cross_rate_path(
            request.base_currency,
            request.quote_currency,
            request.settled_at,
        )

        current_minor = request.base_amount_minor
        legs: list[SettlementLeg] = []
        for quote_obj, inverted in path:
            leg, current_minor = _convert_leg_minor(quote_obj, inverted, current_minor)
            legs.append(leg)

        gross_quote_amount_minor = current_minor
        if request.rebate_bps == 0:
            maker_rebate_minor = 0
        else:
            maker_rebate_minor = _round_half_even_fraction(
                Fraction(gross_quote_amount_minor * request.rebate_bps, 10_000)
            )
        net_quote_amount_minor = gross_quote_amount_minor - maker_rebate_minor

        return SettlementResult(
            request_id=request.request_id,
            base_currency=request.base_currency,
            quote_currency=request.quote_currency,
            base_amount_minor=request.base_amount_minor,
            gross_quote_amount_minor=gross_quote_amount_minor,
            maker_rebate_minor=maker_rebate_minor,
            net_quote_amount_minor=net_quote_amount_minor,
            legs=legs,
            settled_at=request.settled_at,
        )
