"""Falsification tests for five-asset integer haircut and margin-status policy."""

from __future__ import annotations

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_ASSET_CLASSES: tuple[AssetClass, ...] = tuple(AssetClass)
_MAX_CENTS: int = 10**15


def _assert_snapshot_exact(
    snapshot: MarginSnapshot,
    positions: tuple[CollateralPosition, ...],
    loan_cents: int,
    maintenance_bps: int,
) -> None:
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // 10_000
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    expected_shortfall = max(0, expected_req - expected_eff)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


def _assert_status_at_cash_level(
    evaluator: MarginPolicyEvaluator,
    cash_cents: int,
    loan_cents: int,
    expected_status: MarginStatus,
) -> None:
    pos = CollateralPosition(
        symbol="CASH_TEST",
        asset_class=AssetClass.CASH,
        market_value_cents=cash_cents,
    )
    snap = evaluator.evaluate((pos,), loan_cents)
    assert snap.status == expected_status


@given(data=st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer bps floor division without float drift up to 10**15."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    count = data.draw(st.integers(min_value=0, max_value=6))
    positions_list: list[CollateralPosition] = []
    for idx in range(count):
        asset = data.draw(st.sampled_from(_ASSET_CLASSES))
        val = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
        positions_list.append(
            CollateralPosition(
                symbol=f"POS_{idx}",
                asset_class=asset,
                market_value_cents=val,
            )
        )
    positions = tuple(positions_list)
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    _assert_snapshot_exact(snapshot, positions, loan_cents, maintenance_bps)


def test_large_integer_precision_no_float_drift() -> None:
    """Verify exact floor division at 10**15 cents where float64 loses precision."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=3_333, warning_buffer_bps=1_000)
    pos = CollateralPosition(
        symbol="TREASURY_BIG",
        asset_class=AssetClass.TREASURY,
        market_value_cents=10**15 - 1,
    )
    loan_cents = 10**15 - 3
    snapshot = evaluator.evaluate((pos,), loan_cents)
    _assert_snapshot_exact(snapshot, (pos,), loan_cents, 3_333)


@given(
    loan_cents=st.integers(min_value=0, max_value=_MAX_CENTS),
    maintenance_bps=st.integers(min_value=1, max_value=10_000),
    warning_buffer_bps=st.integers(min_value=0, max_value=10_000),
)
def test_margin_status_boundary_transitions(
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """INV-002: Partition [0, req)->LIQUIDATE, [req, warn)->WARNING, [warn, inf)->HEALTHY."""
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // 10_000
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    if req > 0:
        _assert_status_at_cash_level(evaluator, req - 1, loan_cents, MarginStatus.LIQUIDATE)
    if warn > req:
        _assert_status_at_cash_level(evaluator, req, loan_cents, MarginStatus.WARNING)
        _assert_status_at_cash_level(evaluator, warn - 1, loan_cents, MarginStatus.WARNING)
    _assert_status_at_cash_level(evaluator, warn, loan_cents, MarginStatus.HEALTHY)
    _assert_status_at_cash_level(evaluator, warn + 1, loan_cents, MarginStatus.HEALTHY)


def test_invalid_inputs_rejected() -> None:
    """Out-of-bound parameters and negative values must raise validation errors."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        evaluator.evaluate((), -1)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        CollateralPosition(symbol="BAD", asset_class=AssetClass.CASH, market_value_cents=-1)
