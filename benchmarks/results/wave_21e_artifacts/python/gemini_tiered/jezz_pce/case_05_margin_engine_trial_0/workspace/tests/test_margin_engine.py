"""Falsification tests for five-asset integer haircut and margin-status engine."""

from typing import Final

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
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

MAX_TEST_CENTS: Final[int] = 10**15


def _check_status_at_collateral(
    evaluator: MarginPolicyEvaluator,
    loan_cents: int,
    collateral_cents: int,
    expected_status: MarginStatus,
) -> None:
    positions = (
        CollateralPosition(
            symbol="CASH_BOUNDARY",
            asset_class=AssetClass.CASH,
            market_value_cents=collateral_cents,
        ),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)
    assert snapshot.effective_collateral_cents == collateral_cents
    assert snapshot.status is expected_status


@given(st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer bps floor division with zero float drift up to 10**15 cents."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))
    loan_cents = data.draw(st.integers(min_value=0, max_value=MAX_TEST_CENTS))
    raw_positions = data.draw(
        st.lists(
            st.tuples(
                st.sampled_from(tuple(AssetClass)),
                st.integers(min_value=0, max_value=MAX_TEST_CENTS),
            ),
            min_size=0,
            max_size=12,
        )
    )
    positions = tuple(
        CollateralPosition(
            symbol=f"POS_{idx}",
            asset_class=asset_class,
            market_value_cents=market_value,
        )
        for idx, (asset_class, market_value) in enumerate(raw_positions)
    )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)

    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    expected_shortfall = max(0, expected_req - expected_eff)

    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


def test_large_integer_precision_boundary() -> None:
    """INV-001: Verify exact integer arithmetic at 10**15 cents where float64 drifts."""
    positions = (
        CollateralPosition(
            symbol="BIG_TREASURY",
            asset_class=AssetClass.TREASURY,
            market_value_cents=MAX_TEST_CENTS - 1,
        ),
    )
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_001, warning_buffer_bps=500)
    snapshot = evaluator.evaluate(positions=positions, loan_cents=MAX_TEST_CENTS - 1)
    expected_eff = ((MAX_TEST_CENTS - 1) * 9_500) // BPS_DENOMINATOR
    expected_req = ((MAX_TEST_CENTS - 1) * 8_001) // BPS_DENOMINATOR
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == 0


@given(st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))
    loan_cents = data.draw(st.integers(min_value=0, max_value=10**12))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR

    if req > 0:
        _check_status_at_collateral(evaluator, loan_cents, req - 1, MarginStatus.LIQUIDATE)
        _check_status_at_collateral(evaluator, loan_cents, 0, MarginStatus.LIQUIDATE)

    at_req_status = MarginStatus.WARNING if req < warn else MarginStatus.HEALTHY
    _check_status_at_collateral(evaluator, loan_cents, req, at_req_status)

    if warn > req:
        _check_status_at_collateral(evaluator, loan_cents, warn - 1, MarginStatus.WARNING)

    _check_status_at_collateral(evaluator, loan_cents, warn, MarginStatus.HEALTHY)
    _check_status_at_collateral(evaluator, loan_cents, warn + 1, MarginStatus.HEALTHY)


def test_invalid_inputs_rejected() -> None:
    """Boundary validation rejects out-of-range bps and negative cents."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        CollateralPosition(symbol="BAD", asset_class=AssetClass.CASH, market_value_cents=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        evaluator.evaluate(positions=(), loan_cents=-1)
