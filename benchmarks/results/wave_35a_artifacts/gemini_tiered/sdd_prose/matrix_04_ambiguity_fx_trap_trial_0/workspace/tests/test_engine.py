"""Unit tests for the multi-currency FX cross-rate settlement engine."""

from pydantic import ValidationError
import pytest

from fx_settle import (
    BPS_DENOMINATOR,
    RATE_SCALE,
    FxQuote,
    FxSettlementEngine,
    LiquidityRole,
    RebateSchedule,
    RoundingMode,
    SettlementRequest,
    round_integer_ratio,
)


def _make_quote(
    quote_id: str,
    base_currency: str,
    quote_currency: str,
    rate_scaled: int,
    quoted_at_ms: int = 1_000,
    expires_at_ms: int = 5_000,
) -> FxQuote:
    return FxQuote(
        quote_id=quote_id,
        base_currency=base_currency,
        quote_currency=quote_currency,
        rate_scaled=rate_scaled,
        quoted_at_ms=quoted_at_ms,
        expires_at_ms=expires_at_ms,
    )


class TestModelValidation:
    def test_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            FxQuote.model_validate(
                {
                    "quote_id": "q1",
                    "base_currency": "EUR",
                    "quote_currency": "USD",
                    "rate_scaled": 1_100_000,
                    "quoted_at_ms": 1_000,
                    "expires_at_ms": 5_000,
                    "extra_field": 123,
                }
            )
        with pytest.raises(ValidationError):
            RebateSchedule.model_validate({"maker_rebate_bps": 5, "extra": 1})
        with pytest.raises(ValidationError):
            SettlementRequest.model_validate(
                {
                    "trade_id": "t1",
                    "source_currency": "EUR",
                    "target_currency": "USD",
                    "source_amount_minor": 1_000,
                    "role": "maker",
                    "settlement_timestamp_ms": 2_000,
                    "unexpected": True,
                }
            )

    def test_models_are_frozen(self) -> None:
        quote = _make_quote("q1", "EUR", "USD", 1_100_000)
        with pytest.raises(ValidationError):
            quote.rate_scaled = 1_200_000  # type: ignore[misc]

    @pytest.mark.parametrize("bad_ccy", ["", "US", "USDD", "eur", "123", "EÜR"])
    def test_invalid_currency_codes_rejected(self, bad_ccy: str) -> None:
        with pytest.raises(ValidationError):
            _make_quote("q1", bad_ccy, "USD", 1_100_000)
        with pytest.raises(ValidationError):
            SettlementRequest(
                trade_id="t1",
                source_currency="EUR",
                target_currency=bad_ccy,
                source_amount_minor=1_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_000,
            )

    def test_quote_invariants(self) -> None:
        with pytest.raises(ValidationError):
            _make_quote("   ", "EUR", "USD", 1_100_000)
        with pytest.raises(ValidationError):
            _make_quote("q1", "USD", "USD", 1_000_000)
        with pytest.raises(ValidationError):
            _make_quote("q1", "EUR", "USD", 0)
        with pytest.raises(ValidationError):
            _make_quote("q1", "EUR", "USD", -100)
        with pytest.raises(ValidationError):
            _make_quote("q1", "EUR", "USD", 1_100_000, quoted_at_ms=5_000, expires_at_ms=5_000)
        with pytest.raises(ValidationError):
            _make_quote("q1", "EUR", "USD", 1_100_000, quoted_at_ms=6_000, expires_at_ms=5_000)

    def test_rebate_schedule_bounds(self) -> None:
        with pytest.raises(ValidationError):
            RebateSchedule(maker_rebate_bps=-1)
        with pytest.raises(ValidationError):
            RebateSchedule(taker_fee_bps=-1)
        with pytest.raises(ValidationError):
            RebateSchedule(maker_rebate_bps=BPS_DENOMINATOR)
        with pytest.raises(ValidationError):
            RebateSchedule(taker_fee_bps=BPS_DENOMINATOR)

    def test_settlement_request_bounds(self) -> None:
        with pytest.raises(ValidationError):
            SettlementRequest(
                trade_id="",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=100,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=2_000,
            )
        with pytest.raises(ValidationError):
            SettlementRequest(
                trade_id="t1",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=0,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=2_000,
            )
        with pytest.raises(ValidationError):
            SettlementRequest(
                trade_id="t1",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=100,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=-1,
            )

    def test_engine_and_rounding_validation(self) -> None:
        with pytest.raises(ValueError, match="max_hops"):
            FxSettlementEngine([], max_hops=0)
        with pytest.raises(ValueError, match="denominator"):
            round_integer_ratio(10, 0)
        with pytest.raises(ValueError, match="denominator"):
            round_integer_ratio(10, -2)


class TestExactIntegerRounding:
    @pytest.mark.parametrize(
        ("num", "den", "mode", "expected"),
        [
            (5, 2, RoundingMode.HALF_EVEN, 2),
            (7, 2, RoundingMode.HALF_EVEN, 4),
            (-5, 2, RoundingMode.HALF_EVEN, -2),
            (-7, 2, RoundingMode.HALF_EVEN, -4),
            (5, 2, RoundingMode.HALF_UP, 3),
            (7, 2, RoundingMode.HALF_UP, 4),
            (-5, 2, RoundingMode.HALF_UP, -3),
            (-7, 2, RoundingMode.HALF_UP, -4),
            (5, 2, RoundingMode.FLOOR, 2),
            (7, 2, RoundingMode.FLOOR, 3),
            (-5, 2, RoundingMode.FLOOR, -3),
            (5, 2, RoundingMode.CEILING, 3),
            (7, 2, RoundingMode.CEILING, 4),
            (-5, 2, RoundingMode.CEILING, -2),
            (0, 7, RoundingMode.HALF_EVEN, 0),
            (0, 7, RoundingMode.CEILING, 0),
            (4, 2, RoundingMode.CEILING, 2),
            (-4, 2, RoundingMode.CEILING, -2),
            (1, 3, RoundingMode.HALF_EVEN, 0),
            (2, 3, RoundingMode.HALF_EVEN, 1),
        ],
    )
    def test_rounding_modes(self, num: int, den: int, mode: RoundingMode, expected: int) -> None:
        assert round_integer_ratio(num, den, mode) == expected


class TestSettlementRoutingAndFees:
    def test_direct_settlement_maker_and_taker(self) -> None:
        engine = FxSettlementEngine(
            quotes=[_make_quote("q1", "EUR", "USD", 1_100_000)],
            rebate_schedule=RebateSchedule(maker_rebate_bps=5, taker_fee_bps=15),
        )
        maker_res = engine.settle(
            SettlementRequest(
                trade_id="T-1",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=100_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_000,
                rounding_mode=RoundingMode.HALF_EVEN,
            )
        )
        assert maker_res.gross_target_amount_minor == 110_000
        assert maker_res.fee_or_rebate_minor == 55
        assert maker_res.net_target_amount_minor == 110_055
        assert maker_res.effective_rate_scaled == 1_100_000
        assert maker_res.route_currencies == ("EUR", "USD")
        assert maker_res.used_quote_ids == ("q1",)

        taker_res = engine.settle(
            SettlementRequest(
                trade_id="T-2",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=100_000,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert taker_res.gross_target_amount_minor == 110_000
        assert taker_res.fee_or_rebate_minor == -165
        assert taker_res.net_target_amount_minor == 109_835
        assert (
            taker_res.net_target_amount_minor
            == taker_res.gross_target_amount_minor + taker_res.fee_or_rebate_minor
        )

    def test_inverse_quote_derivation_exact(self) -> None:
        engine = FxSettlementEngine(quotes=[_make_quote("q1", "EUR", "USD", 1_250_000)])
        res = engine.settle(
            SettlementRequest(
                trade_id="T-INV",
                source_currency="USD",
                target_currency="EUR",
                source_amount_minor=100_000,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert res.gross_target_amount_minor == 80_000
        assert res.effective_rate_scaled == 800_000
        assert res.route_currencies == ("USD", "EUR")
        assert res.used_quote_ids == ("q1",)
        assert res.fee_or_rebate_minor == 0
        assert res.net_target_amount_minor == 80_000

    def test_multi_hop_single_final_rounding_avoids_drift(self) -> None:
        # EUR -> USD = 1.10, USD -> JPY = 150.00 => exact composed rate 165
        engine = FxSettlementEngine(
            quotes=[
                _make_quote("q1", "EUR", "USD", 1_100_000),
                _make_quote("q2", "USD", "JPY", 150_000_000),
            ]
        )
        res = engine.settle(
            SettlementRequest(
                trade_id="T-MH1",
                source_currency="EUR",
                target_currency="JPY",
                source_amount_minor=1_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert res.gross_target_amount_minor == 165_000
        assert res.effective_rate_scaled == 165_000_000
        assert res.route_currencies == ("EUR", "USD", "JPY")
        assert res.used_quote_ids == ("q1", "q2")

        # Verify single final rounding vs intermediate hop rounding:
        # A -> B: 1 / 3 (rate_scaled=333_333 -> 0.333333), B -> C: 3.000000
        # With exact inverse of (B -> A = 3.0) and (B -> C = 3.0), composed rate A -> C is 1.0!
        engine_exact = FxSettlementEngine(
            quotes=[
                _make_quote("q_ba", "BBB", "AAA", 3_000_000),
                _make_quote("q_bc", "BBB", "CCC", 3_000_000),
            ]
        )
        res_exact = engine_exact.settle(
            SettlementRequest(
                trade_id="T-MH2",
                source_currency="AAA",
                target_currency="CCC",
                source_amount_minor=10_000,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert res_exact.gross_target_amount_minor == 10_000
        assert res_exact.effective_rate_scaled == RATE_SCALE

    def test_lexicographical_route_tie_breaking(self) -> None:
        engine = FxSettlementEngine(
            quotes=[
                _make_quote("q_z1", "AAA", "ZZZ", 1_000_000),
                _make_quote("q_z2", "ZZZ", "DDD", 1_000_000),
                _make_quote("q_b1", "AAA", "BBB", 1_000_000),
                _make_quote("q_b2", "BBB", "DDD", 1_000_000),
            ]
        )
        res = engine.settle(
            SettlementRequest(
                trade_id="T-LEX",
                source_currency="AAA",
                target_currency="DDD",
                source_amount_minor=1_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert res.route_currencies == ("AAA", "BBB", "DDD")
        assert res.used_quote_ids == ("q_b1", "q_b2")

    def test_same_currency_identity_settlement(self) -> None:
        engine = FxSettlementEngine(
            quotes=[],
            rebate_schedule=RebateSchedule(maker_rebate_bps=10, taker_fee_bps=20),
        )
        res = engine.settle(
            SettlementRequest(
                trade_id="T-ID",
                source_currency="USD",
                target_currency="USD",
                source_amount_minor=50_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert res.gross_target_amount_minor == 50_000
        assert res.fee_or_rebate_minor == 50
        assert res.net_target_amount_minor == 50_050
        assert res.effective_rate_scaled == RATE_SCALE
        assert res.route_currencies == ("USD",)
        assert res.used_quote_ids == ()

    def test_fee_rounding_sensitivity(self) -> None:
        engine = FxSettlementEngine(
            quotes=[_make_quote("q1", "EUR", "USD", 1_000_000)],
            rebate_schedule=RebateSchedule(maker_rebate_bps=5, taker_fee_bps=5),
        )
        # gross=1000, bps=5 => 5000 / 10000 = 0.5
        res_even = engine.settle(
            SettlementRequest(
                trade_id="T-FE1",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=1_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_000,
                rounding_mode=RoundingMode.HALF_EVEN,
            )
        )
        assert res_even.fee_or_rebate_minor == 0
        assert res_even.net_target_amount_minor == 1_000

        res_up = engine.settle(
            SettlementRequest(
                trade_id="T-FE2",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=1_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_000,
                rounding_mode=RoundingMode.HALF_UP,
            )
        )
        assert res_up.fee_or_rebate_minor == 1
        assert res_up.net_target_amount_minor == 1_001


class TestFreshnessAndCycleProtection:
    def test_freshness_boundaries_and_stale_rejection(self) -> None:
        engine = FxSettlementEngine(
            quotes=[
                _make_quote(
                    "q_win", "EUR", "USD", 1_100_000, quoted_at_ms=1_000, expires_at_ms=5_000
                )
            ]
        )
        # Exact quoted_at_ms is valid
        res_start = engine.settle(
            SettlementRequest(
                trade_id="T-S1",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=1_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=1_000,
            )
        )
        assert res_start.gross_target_amount_minor == 1_100

        # Exact expires_at_ms is expired
        with pytest.raises(ValueError, match="stale|expired"):
            engine.settle(
                SettlementRequest(
                    trade_id="T-S2",
                    source_currency="EUR",
                    target_currency="USD",
                    source_amount_minor=1_000,
                    role=LiquidityRole.MAKER,
                    settlement_timestamp_ms=5_000,
                )
            )

        # Past expiration is expired
        with pytest.raises(ValueError, match="stale|expired"):
            engine.settle(
                SettlementRequest(
                    trade_id="T-S3",
                    source_currency="EUR",
                    target_currency="USD",
                    source_amount_minor=1_000,
                    role=LiquidityRole.MAKER,
                    settlement_timestamp_ms=6_000,
                )
            )

        # Before quoted_at_ms is not yet effective
        with pytest.raises(ValueError, match="not yet effective"):
            engine.settle(
                SettlementRequest(
                    trade_id="T-S4",
                    source_currency="EUR",
                    target_currency="USD",
                    source_amount_minor=1_000,
                    role=LiquidityRole.MAKER,
                    settlement_timestamp_ms=999,
                )
            )

    def test_bypass_stale_direct_quote_via_fresh_bridge(self) -> None:
        engine = FxSettlementEngine(
            quotes=[
                _make_quote(
                    "q_direct_stale", "EUR", "JPY", 160_000_000, quoted_at_ms=500, expires_at_ms=1_500
                ),
                _make_quote("q1", "EUR", "USD", 1_100_000, quoted_at_ms=1_000, expires_at_ms=5_000),
                _make_quote("q2", "USD", "JPY", 150_000_000, quoted_at_ms=1_000, expires_at_ms=5_000),
            ]
        )
        res = engine.settle(
            SettlementRequest(
                trade_id="T-BYPASS",
                source_currency="EUR",
                target_currency="JPY",
                source_amount_minor=1_000,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert res.route_currencies == ("EUR", "USD", "JPY")
        assert res.used_quote_ids == ("q1", "q2")
        assert res.gross_target_amount_minor == 165_000

    def test_freshest_quote_tie_breaking(self) -> None:
        engine = FxSettlementEngine(
            quotes=[
                _make_quote("q_old", "EUR", "USD", 1_050_000, quoted_at_ms=1_000, expires_at_ms=6_000),
                _make_quote("q_b", "EUR", "USD", 1_100_000, quoted_at_ms=2_000, expires_at_ms=6_000),
                _make_quote("q_a", "EUR", "USD", 1_120_000, quoted_at_ms=2_000, expires_at_ms=6_000),
            ]
        )
        res = engine.settle(
            SettlementRequest(
                trade_id="T-TIE",
                source_currency="EUR",
                target_currency="USD",
                source_amount_minor=1_000,
                role=LiquidityRole.MAKER,
                settlement_timestamp_ms=2_500,
            )
        )
        assert res.used_quote_ids == ("q_a",)
        assert res.gross_target_amount_minor == 1_120

    def test_cycle_protection_and_max_hops_enforcement(self) -> None:
        quotes = [
            _make_quote("q_ab", "AAA", "BBB", 1_000_000),
            _make_quote("q_bc", "BBB", "CCC", 1_000_000),
            _make_quote("q_ca", "CCC", "AAA", 1_000_000),
            _make_quote("q_cd", "CCC", "DDD", 2_000_000),
        ]
        engine_2 = FxSettlementEngine(quotes=quotes, max_hops=2)
        with pytest.raises(ValueError, match="max_hops=2"):
            engine_2.settle(
                SettlementRequest(
                    trade_id="T-CYC-FAIL",
                    source_currency="AAA",
                    target_currency="DDD",
                    source_amount_minor=1_000,
                    role=LiquidityRole.TAKER,
                    settlement_timestamp_ms=2_000,
                )
            )

        engine_3 = FxSettlementEngine(quotes=quotes, max_hops=3)
        res = engine_3.settle(
            SettlementRequest(
                trade_id="T-CYC-OK",
                source_currency="AAA",
                target_currency="DDD",
                source_amount_minor=1_000,
                role=LiquidityRole.TAKER,
                settlement_timestamp_ms=2_000,
            )
        )
        assert res.route_currencies == ("AAA", "BBB", "CCC", "DDD")
        assert res.used_quote_ids == ("q_ab", "q_bc", "q_cd")
        assert res.gross_target_amount_minor == 2_000
