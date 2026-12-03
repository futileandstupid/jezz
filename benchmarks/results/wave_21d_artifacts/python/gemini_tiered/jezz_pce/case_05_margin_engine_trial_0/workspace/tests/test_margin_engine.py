"""Falsification tests for the five-asset integer haircut and margin policy engine."""

from __future__ import annotations

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BPS_DENOMINATOR,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator


def _assert_status_partition(
    snapshot: MarginSnapshot,
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """Verify MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR
    eff = snapshot.effective_collateral_cents
    if eff < req:
        assert snapshot.status == MarginStatus.LIQUIDATE
        assert snapshot.shortfall_cents == req - eff
        return
    if eff < warn:
        assert snapshot.status == MarginStatus.WARNING
        assert snapshot.shortfall_cents == 0
        return
    assert snapshot.status == MarginStatus.HEALTHY
    assert snapshot.shortfall_cents == 0


@given(st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer bps floor division with zero float drift up to 10**15 cents."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=10**15))
    raw_positions = data.draw(
        st.lists(
            st.tuples(
                st.sampled_from(list(AssetClass)),
                st.integers(min_value=0, max_value=10**15),
            ),
            min_size=0,
            max_size=8,
        )
    )
    positions = tuple(
        CollateralPosition(
            symbol=f"POS_{idx}",
            asset_class=asset_class,
            market_value_cents=market_value_cents,
        )
        for idx, (asset_class, market_value_cents) in enumerate(raw_positions)
    )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = sum(
        (p.market_value_cents * ASSET_HAIRCUT_BPS[p.asset_class]) // BPS_DENOMINATOR
        for p in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    expected_shortfall = max(0, expected_req - expected_eff)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


def test_large_integer_precision_no_float_drift() -> None:
    """Verify 10**15-cent positions preserve exact integer floor division without float drift."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=500)
    positions = (
        CollateralPosition(
            symbol="UST_10Y",
            asset_class=AssetClass.TREASURY,
            market_value_cents=10**15 - 1,
        ),
        CollateralPosition(
            symbol="BTC_CORE",
            asset_class=AssetClass.CRYPTO,
            market_value_cents=10**15 - 3,
        ),
    )
    loan_cents = 10**15 - 7
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = ((10**15 - 1) * 9_500) // 10_000 + ((10**15 - 3) * 4_000) // 10_000
    expected_req = ((10**15 - 7) * 3_333) // 10_000
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)


@given(st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: MarginStatus partitions [0, req) -> LIQUIDATE, [req, warn) -> WARNING, [warn, inf) -> HEALTHY."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=10**15))
    cash_cents = data.draw(st.integers(min_value=0, max_value=10**15))
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    positions = (
        CollateralPosition(
            symbol="USD_CASH",
            asset_class=AssetClass.CASH,
            market_value_cents=cash_cents,
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    _assert_status_partition(snapshot, loan_cents, maintenance_bps, warning_buffer_bps)


def test_exact_boundary_points_status_transitions() -> None:
    """Check exact off-by-one boundaries around required_margin_cents and warn_level."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=2_500, warning_buffer_bps=500)
    loan_cents = 100_000
    req = 25_000
    warn = 30_000
    for eff_cents, expected_status in (
        (req - 1, MarginStatus.LIQUIDATE),
        (req, MarginStatus.WARNING),
        (warn - 1, MarginStatus.WARNING),
        (warn, MarginStatus.HEALTHY),
    ):
        pos = (
            CollateralPosition(
                symbol="USD",
                asset_class=AssetClass.CASH,
                market_value_cents=eff_cents,
            ),
        )
        snap = evaluator.evaluate(pos, loan_cents)
        assert snap.status == expected_status

    zero_buf = MarginPolicyEvaluator(maintenance_bps=2_500, warning_buffer_bps=0)
    at_req = zero_buf.evaluate(
        (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=req),),
        loan_cents,
    )
    assert at_req.status == MarginStatus.HEALTHY


def test_invalid_margin_inputs_raise() -> None:
    """Verify out-of-bounds parameters raise explicit validation or contract errors."""
    invalid_errors = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(invalid_errors):
        MarginPolicyEvaluator(maintenance_bps=0, warning_buffer_bps=0)
    with pytest.raises(invalid_errors):
        MarginPolicyEvaluator(maintenance_bps=10_001, warning_buffer_bps=0)
    with pytest.raises(invalid_errors):
        MarginPolicyEvaluator(maintenance_bps=1_000, warning_buffer_bps=-1)
    with pytest.raises(invalid_errors):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=1_000, warning_buffer_bps=0)
    with pytest.raises(invalid_errors):
        evaluator.evaluate((), -1)
