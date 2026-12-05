"""Falsification tests for five-asset integer haircut and margin policy engine."""

from hypothesis import given, strategies as st
import pytest

from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

MAX_TEST_CENTS = 10**15


def _assert_partition_status(
    snapshot: MarginSnapshot,
    required_cents: int,
    warn_cents: int,
) -> None:
    eff = snapshot.effective_collateral_cents
    if eff < required_cents:
        assert snapshot.status == MarginStatus.LIQUIDATE
        assert snapshot.status.value == "liquidate"
        return
    if eff < warn_cents:
        assert snapshot.status == MarginStatus.WARNING
        assert snapshot.status.value == "warning"
        return
    assert snapshot.status == MarginStatus.HEALTHY
    assert snapshot.status.value == "healthy"


def _evaluate_cash(
    evaluator: MarginPolicyEvaluator,
    cash_cents: int,
    loan_cents: int,
) -> MarginSnapshot:
    position = CollateralPosition(
        symbol="USD_CASH",
        asset_class=AssetClass.CASH,
        market_value_cents=cash_cents,
    )
    return evaluator.evaluate((position,), loan_cents)


@given(data=st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer bps floor division with zero float drift up to 10**15 cents."""
    asset_classes = tuple(AssetClass)
    count = data.draw(st.integers(min_value=0, max_value=8))
    positions: list[CollateralPosition] = []
    for idx in range(count):
        asset_class = data.draw(st.sampled_from(asset_classes))
        mv = data.draw(st.integers(min_value=0, max_value=MAX_TEST_CENTS))
        positions.append(
            CollateralPosition(
                symbol=f"POS_{idx}",
                asset_class=asset_class,
                market_value_cents=mv,
            )
        )
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=MAX_TEST_CENTS))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(tuple(positions), loan_cents)

    expected_eff = sum(
        (p.market_value_cents * ASSET_HAIRCUT_BPS[p.asset_class]) // 10_000
        for p in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    expected_shortfall = max(0, expected_req - expected_eff)

    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


def test_exact_integer_haircut_large_value_no_float_drift() -> None:
    """Verify 10**15 cents with non-100% haircut avoids IEEE-754 float64 precision loss."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_001, warning_buffer_bps=0)
    pos = CollateralPosition(
        symbol="TSY_LARGE",
        asset_class=AssetClass.TREASURY,
        market_value_cents=10**15 - 1,
    )
    snapshot = evaluator.evaluate((pos,), 10**15 - 1)
    expected_eff = ((10**15 - 1) * 9_500) // 10_000
    expected_req = ((10**15 - 1) * 5_001) // 10_000
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == 0


@given(data=st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: MarginStatus partitions [0, req) -> LIQUIDATE, [req, warn) -> WARNING, [warn, inf) -> HEALTHY."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=MAX_TEST_CENTS))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // 10_000
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000

    if req > 0:
        below_req = _evaluate_cash(evaluator, req - 1, loan_cents)
        _assert_partition_status(below_req, req, warn)
        assert below_req.shortfall_cents == 1

    at_req = _evaluate_cash(evaluator, req, loan_cents)
    _assert_partition_status(at_req, req, warn)
    assert at_req.shortfall_cents == 0

    if warn > req:
        below_warn = _evaluate_cash(evaluator, warn - 1, loan_cents)
        _assert_partition_status(below_warn, req, warn)

    at_warn = _evaluate_cash(evaluator, warn, loan_cents)
    _assert_partition_status(at_warn, req, warn)
    assert at_warn.status == MarginStatus.HEALTHY

    probe_eff = data.draw(st.integers(min_value=0, max_value=warn + 10_000))
    probed = _evaluate_cash(evaluator, probe_eff, loan_cents)
    _assert_partition_status(probed, req, warn)
