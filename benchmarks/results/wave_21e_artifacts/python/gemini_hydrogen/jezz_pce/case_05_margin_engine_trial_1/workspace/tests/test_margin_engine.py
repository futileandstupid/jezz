"""Falsification tests for five-asset integer haircut and margin-status policy."""

from hypothesis import given, strategies as st
import icontract
import pytest

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_MAX_CENTS = 10**15
_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_snapshot_matches(
    snapshot: MarginSnapshot,
    expected_eff: int,
    expected_req: int,
    expected_status: MarginStatus,
) -> None:
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)
    assert snapshot.status.value == expected_status.value


@given(st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer bps floor division with zero float drift up to 10**15 cents."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    count = data.draw(st.integers(min_value=0, max_value=8))
    positions = tuple(
        CollateralPosition(
            symbol=f"ASSET{i}",
            asset_class=data.draw(st.sampled_from(AssetClass)),
            market_value_cents=data.draw(st.integers(min_value=0, max_value=_MAX_CENTS)),
        )
        for i in range(count)
    )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // 10_000
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)


def test_large_integer_precision_no_float_drift() -> None:
    """INV-001: Verify exact integer floor division at 10**15 cents where float64 drifts."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=7_777, warning_buffer_bps=333)
    positions = (
        CollateralPosition(
            symbol="UST10Y",
            asset_class=AssetClass.TREASURY,
            market_value_cents=_MAX_CENTS - 1,
        ),
        CollateralPosition(
            symbol="BTC",
            asset_class=AssetClass.CRYPTO,
            market_value_cents=_MAX_CENTS - 3,
        ),
    )
    loan_cents = _MAX_CENTS - 7
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = (((_MAX_CENTS - 1) * 9_500) // 10_000) + (((_MAX_CENTS - 3) * 4_000) // 10_000)
    expected_req = (loan_cents * 7_777) // 10_000
    _assert_snapshot_matches(snapshot, expected_eff, expected_req, MarginStatus.HEALTHY)


@given(st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: Partition [0, req) -> LIQUIDATE, [req, warn) -> WARNING, [warn, inf) -> HEALTHY."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // 10_000
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000

    if req > 0:
        liq_pos = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=req - 1),)
        _assert_snapshot_matches(evaluator.evaluate(liq_pos, loan_cents), req - 1, req, MarginStatus.LIQUIDATE)

    if req < warn:
        warn_low = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=req),)
        _assert_snapshot_matches(evaluator.evaluate(warn_low, loan_cents), req, req, MarginStatus.WARNING)
        warn_high = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=warn - 1),)
        _assert_snapshot_matches(evaluator.evaluate(warn_high, loan_cents), warn - 1, req, MarginStatus.WARNING)

    healthy_edge = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=warn),)
    _assert_snapshot_matches(evaluator.evaluate(healthy_edge, loan_cents), warn, req, MarginStatus.HEALTHY)

    healthy_above = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=warn + 1),)
    _assert_snapshot_matches(evaluator.evaluate(healthy_above, loan_cents), warn + 1, req, MarginStatus.HEALTHY)


def test_invalid_inputs_rejected() -> None:
    """Boundary and contract violations raise expected validation errors."""
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=10_001)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(_EXPECTED_ERRORS):
        evaluator.evaluate((), -1)
    with pytest.raises(_EXPECTED_ERRORS):
        CollateralPosition(symbol="", asset_class=AssetClass.CASH, market_value_cents=100)
    with pytest.raises(_EXPECTED_ERRORS):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)
