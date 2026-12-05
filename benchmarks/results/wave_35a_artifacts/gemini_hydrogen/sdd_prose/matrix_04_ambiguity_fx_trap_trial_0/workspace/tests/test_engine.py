from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from fx_settle import (
    CURRENCY_DECIMALS,
    Currency,
    FXQuote,
    FXSettlementEngine,
    SettlementLeg,
    SettlementRequest,
    SettlementResult,
    SettlementSide,
)

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)


def _make_quote(
    quote_id: str = "q1",
    base: Currency = Currency.EUR,
    quote: Currency = Currency.USD,
    rate: Decimal = Decimal("1.1000"),
    quoted_at: datetime = T0,
    expires_at: datetime = T0 + timedelta(seconds=30),
) -> FXQuote:
    return FXQuote(
        quote_id=quote_id,
        base_currency=base,
        quote_currency=quote,
        rate=rate,
        quoted_at=quoted_at,
        expires_at=expires_at,
    )


def _make_request(
    request_id: str = "req-1",
    base: Currency = Currency.EUR,
    quote: Currency = Currency.USD,
    base_amount_minor: int = 100_000,
    side: SettlementSide = SettlementSide.BUY,
    maker_id: str = "maker-1",
    rebate_bps: int = 0,
    settled_at: datetime = T0 + timedelta(seconds=5),
) -> SettlementRequest:
    return SettlementRequest(
        request_id=request_id,
        base_currency=base,
        quote_currency=quote,
        base_amount_minor=base_amount_minor,
        side=side,
        maker_id=maker_id,
        rebate_bps=rebate_bps,
        settled_at=settled_at,
    )


class TestSchemaAndInputValidation:
    def test_extra_fields_rejected_on_all_models(self) -> None:
        with pytest.raises(ValidationError):
            FXQuote.model_validate(
                {
                    "quote_id": "q1",
                    "base_currency": Currency.EUR,
                    "quote_currency": Currency.USD,
                    "rate": Decimal("1.10"),
                    "quoted_at": T0,
                    "expires_at": T0 + timedelta(seconds=10),
                    "unexpected": 1,
                }
            )
        with pytest.raises(ValidationError):
            SettlementRequest.model_validate(
                {
                    "request_id": "r1",
                    "base_currency": Currency.EUR,
                    "quote_currency": Currency.USD,
                    "base_amount_minor": 100,
                    "side": SettlementSide.BUY,
                    "maker_id": "m1",
                    "settled_at": T0,
                    "extra_field": "bad",
                }
            )
        with pytest.raises(ValidationError):
            SettlementLeg.model_validate(
                {
                    "quote_id": "q1",
                    "base_currency": Currency.EUR,
                    "quote_currency": Currency.USD,
                    "inverted": False,
                    "effective_rate": Decimal("1.1"),
                    "input_minor": 100,
                    "output_minor": 110,
                    "extra": True,
                }
            )
        with pytest.raises(ValidationError):
            SettlementResult.model_validate(
                {
                    "request_id": "r1",
                    "base_currency": Currency.EUR,
                    "quote_currency": Currency.USD,
                    "base_amount_minor": 100,
                    "gross_quote_amount_minor": 110,
                    "maker_rebate_minor": 0,
                    "net_quote_amount_minor": 110,
                    "legs": [],
                    "settled_at": T0,
                    "extra": "nope",
                }
            )

    def test_float_and_bool_rejected(self) -> None:
        base_quote = {
            "quote_id": "q1",
            "base_currency": Currency.EUR,
            "quote_currency": Currency.USD,
            "quoted_at": T0,
            "expires_at": T0 + timedelta(seconds=10),
        }
        with pytest.raises(ValidationError):
            FXQuote.model_validate({**base_quote, "rate": 1.10})
        with pytest.raises(ValidationError):
            FXQuote.model_validate({**base_quote, "rate": True})

        base_req = {
            "request_id": "r1",
            "base_currency": Currency.EUR,
            "quote_currency": Currency.USD,
            "base_amount_minor": 100,
            "side": SettlementSide.BUY,
            "maker_id": "m1",
            "settled_at": T0,
        }
        with pytest.raises(ValidationError):
            SettlementRequest.model_validate({**base_req, "base_amount_minor": 100.0})
        with pytest.raises(ValidationError):
            SettlementRequest.model_validate({**base_req, "base_amount_minor": True})
        with pytest.raises(ValidationError):
            SettlementRequest.model_validate({**base_req, "rebate_bps": 5.0})
        with pytest.raises(ValidationError):
            SettlementRequest.model_validate({**base_req, "rebate_bps": False})

    def test_non_positive_and_out_of_range_values_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _make_quote(rate=Decimal("0"))
        with pytest.raises(ValidationError):
            _make_quote(rate=Decimal("-1.25"))
        with pytest.raises(ValidationError):
            _make_quote(rate=Decimal("NaN"))
        with pytest.raises(ValidationError):
            _make_request(base_amount_minor=0)
        with pytest.raises(ValidationError):
            _make_request(base_amount_minor=-500)
        with pytest.raises(ValidationError):
            _make_request(rebate_bps=-1)
        with pytest.raises(ValidationError):
            _make_request(rebate_bps=10_001)

    def test_naive_datetime_rejected(self) -> None:
        naive = datetime(2026, 12, 4, 12, 0, 0)
        with pytest.raises(ValidationError):
            _make_quote(quoted_at=naive)
        with pytest.raises(ValidationError):
            _make_quote(expires_at=naive)
        with pytest.raises(ValidationError):
            _make_request(settled_at=naive)

        engine = FXSettlementEngine([])
        with pytest.raises(ValueError, match="timezone-aware"):
            engine.resolve_cross_rate_path(Currency.EUR, Currency.USD, naive)

    def test_same_currency_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _make_quote(base=Currency.USD, quote=Currency.USD)
        with pytest.raises(ValidationError):
            _make_request(base=Currency.EUR, quote=Currency.EUR)
        engine = FXSettlementEngine([])
        with pytest.raises(ValueError, match="must differ"):
            engine.resolve_cross_rate_path(Currency.USD, Currency.USD, T0)


class TestCrossRateResolution:
    def test_direct_settlement_with_rebate(self) -> None:
        quote = _make_quote(rate=Decimal("1.1000"))
        engine = FXSettlementEngine([quote])
        req = _make_request(base_amount_minor=100_000, rebate_bps=5)

        res = engine.settle(req)
        assert res.gross_quote_amount_minor == 110_000
        assert res.maker_rebate_minor == 55
        assert res.net_quote_amount_minor == 109_945
        assert res.gross_quote_amount_minor == res.net_quote_amount_minor + res.maker_rebate_minor
        assert len(res.legs) == 1
        assert res.legs[0].inverted is False

    def test_inverse_quote_settlement(self) -> None:
        quote = _make_quote(base=Currency.USD, quote=Currency.CAD, rate=Decimal("1.25"))
        engine = FXSettlementEngine([quote])
        req = _make_request(base=Currency.CAD, quote=Currency.USD, base_amount_minor=10_000)

        res = engine.settle(req)
        assert res.gross_quote_amount_minor == 8_000
        assert len(res.legs) == 1
        assert res.legs[0].inverted is True
        assert res.legs[0].effective_rate == Decimal("0.8")

    def test_two_leg_triangulation_with_jpy(self) -> None:
        assert CURRENCY_DECIMALS[Currency.JPY] == 0
        eur_usd = _make_quote(quote_id="q1", base=Currency.EUR, quote=Currency.USD, rate=Decimal("1.10"))
        usd_jpy = _make_quote(quote_id="q2", base=Currency.USD, quote=Currency.JPY, rate=Decimal("150.25"))
        engine = FXSettlementEngine([eur_usd, usd_jpy], pivot_currency=Currency.USD)
        req = _make_request(base=Currency.EUR, quote=Currency.JPY, base_amount_minor=10_000)

        res = engine.settle(req)
        assert len(res.legs) == 2
        assert res.legs[0].output_minor == 11_000
        assert res.legs[1].input_minor == 11_000
        assert res.gross_quote_amount_minor == 16_528

    def test_deterministic_tie_breaking(self) -> None:
        older = _make_quote(quote_id="a-old", rate=Decimal("1.10"), quoted_at=T0)
        newer_b = _make_quote(quote_id="b-new", rate=Decimal("1.20"), quoted_at=T0 + timedelta(seconds=2))
        newer_a = _make_quote(quote_id="a-new", rate=Decimal("1.25"), quoted_at=T0 + timedelta(seconds=2))
        engine = FXSettlementEngine([older, newer_b, newer_a])
        req = _make_request(base_amount_minor=10_000, settled_at=T0 + timedelta(seconds=5))

        res = engine.settle(req)
        assert res.legs[0].quote_id == "a-new"
        assert res.gross_quote_amount_minor == 12_500

    def test_fallback_from_stale_direct_to_fresh_triangulated_path(self) -> None:
        stale_direct = _make_quote(
            quote_id="stale-eur-jpy",
            base=Currency.EUR,
            quote=Currency.JPY,
            rate=Decimal("160.00"),
            quoted_at=T0 - timedelta(seconds=40),
            expires_at=T0 + timedelta(minutes=5),
        )
        eur_usd = _make_quote(quote_id="q1", base=Currency.EUR, quote=Currency.USD, rate=Decimal("1.10"))
        usd_jpy = _make_quote(quote_id="q2", base=Currency.USD, quote=Currency.JPY, rate=Decimal("150.00"))
        engine = FXSettlementEngine([stale_direct, eur_usd, usd_jpy], max_quote_age_seconds=30)
        req = _make_request(base=Currency.EUR, quote=Currency.JPY, base_amount_minor=10_000)

        res = engine.settle(req)
        assert len(res.legs) == 2
        assert res.gross_quote_amount_minor == 16_500


class TestStaleAndExpirationGuards:
    def test_expired_quote_rejected(self) -> None:
        quote = _make_quote(quoted_at=T0, expires_at=T0 + timedelta(seconds=10))
        engine = FXSettlementEngine([quote])
        req = _make_request(settled_at=T0 + timedelta(seconds=11))

        with pytest.raises(ValueError, match="expired"):
            engine.settle(req)

    def test_stale_quote_rejected(self) -> None:
        quote = _make_quote(quoted_at=T0, expires_at=T0 + timedelta(minutes=5))
        engine = FXSettlementEngine([quote], max_quote_age_seconds=30)
        req = _make_request(settled_at=T0 + timedelta(seconds=31))

        with pytest.raises(ValueError, match="stale"):
            engine.settle(req)

    def test_future_dated_and_invalid_window_rejected(self) -> None:
        future_q = _make_quote(quote_id="fut", quoted_at=T0 + timedelta(seconds=10), expires_at=T0 + timedelta(seconds=20))
        inv_q = _make_quote(quote_id="inv", quoted_at=T0, expires_at=T0 - timedelta(seconds=1))
        engine = FXSettlementEngine([future_q, inv_q])
        req = _make_request(settled_at=T0 + timedelta(seconds=5))

        with pytest.raises(ValueError, match="future_dated"):
            engine.settle(req)

    def test_negative_max_quote_age_rejected(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            FXSettlementEngine([], max_quote_age_seconds=-1)
        with pytest.raises(ValueError, match="non-negative"):
            FXSettlementEngine([], max_quote_age_seconds=True)


class TestRoundingAndConservation:
    def test_round_half_even_on_rebate_ties(self) -> None:
        quote = _make_quote(base=Currency.EUR, quote=Currency.USD, rate=Decimal("1.00"))
        engine = FXSettlementEngine([quote])

        # 5_000 * 1 / 10_000 = 0.5 -> rounds half-to-even to 0
        res_even_down = engine.settle(_make_request(base_amount_minor=5_000, rebate_bps=1))
        assert res_even_down.maker_rebate_minor == 0
        assert res_even_down.net_quote_amount_minor == 5_000

        # 15_000 * 1 / 10_000 = 1.5 -> rounds half-to-even to 2
        res_even_up = engine.settle(_make_request(base_amount_minor=15_000, rebate_bps=1))
        assert res_even_up.maker_rebate_minor == 2
        assert res_even_up.net_quote_amount_minor == 14_998

    def test_rebate_bps_boundaries_and_conservation(self) -> None:
        quote = _make_quote(base=Currency.EUR, quote=Currency.USD, rate=Decimal("1.2345"))
        engine = FXSettlementEngine([quote])

        res_zero = engine.settle(_make_request(base_amount_minor=10_000, rebate_bps=0))
        assert res_zero.maker_rebate_minor == 0
        assert res_zero.net_quote_amount_minor == res_zero.gross_quote_amount_minor

        res_full = engine.settle(_make_request(base_amount_minor=10_000, rebate_bps=10_000))
        assert res_full.maker_rebate_minor == res_full.gross_quote_amount_minor
        assert res_full.net_quote_amount_minor == 0
        assert res_full.gross_quote_amount_minor == res_full.net_quote_amount_minor + res_full.maker_rebate_minor
