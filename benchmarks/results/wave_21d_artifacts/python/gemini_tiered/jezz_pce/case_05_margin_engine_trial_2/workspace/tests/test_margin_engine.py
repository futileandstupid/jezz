"""Falsification and boundary tests for the five-asset integer margin engine."""

from hypothesis import given
from hypothesis import strategies as st
import icontract
import pytest

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BASIS_POINTS_SCALE,
    AssetClass,
    CollateralPosition,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_MAX_TEST_CENTS: int = 10**15


def _assert_boundary_case(
    evaluator: MarginPolicyEvaluator,
    loan_cents: int,
    eff_cents: int,
    expected_status: MarginStatus,
    expected_shortfall: int,
) -> None:
    """Verify single boundary evaluation matches expected status and shortfall."""
    pos = CollateralPosition(
        symbol="CASH_BOUNDARY",
        asset_class=AssetClass.CASH,
        market_value_cents=eff_cents,
    )
    snapshot = evaluator.evaluate(positions=(pos,), loan_cents=loan_cents)
    assert snapshot.effective_collateral_cents == eff_cents
    assert snapshot.shortfall_cents == expected_shortfall
    assert snapshot.status.value == expected_status.value


@given(st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer basis-point floor division with zero float drift."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BASIS_POINTS_SCALE))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BASIS_POINTS_SCALE))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_TEST_CENTS))
    raw_positions = data.draw(
        st.lists(
            st.tuples(
                st.sampled_from(list(AssetClass)),
                st.integers(min_value=0, max_value=_MAX_TEST_CENTS),
            ),
            min_size=0,
            max_size=8,
        )
    )
    positions = tuple(
        CollateralPosition(
            symbol=f"POS_{idx}",
            asset_class=asset_class,
            market_value_cents=value_cents,
        )
        for idx, (asset_class, value_cents) in enumerate(raw_positions)
    )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BASIS_POINTS_SCALE
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BASIS_POINTS_SCALE
    expected_shortfall = max(0, expected_req - expected_eff)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


@given(st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BASIS_POINTS_SCALE))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BASIS_POINTS_SCALE))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_TEST_CENTS))
    extra_cents = data.draw(st.integers(min_value=0, max_value=10**12))
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // BASIS_POINTS_SCALE
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BASIS_POINTS_SCALE
    if req > 0:
        _assert_boundary_case(evaluator, loan_cents, 0, MarginStatus.LIQUIDATE, req)
        _assert_boundary_case(evaluator, loan_cents, req - 1, MarginStatus.LIQUIDATE, 1)
    at_req_status = MarginStatus.WARNING if req < warn else MarginStatus.HEALTHY
    _assert_boundary_case(evaluator, loan_cents, req, at_req_status, 0)
    if warn > req:
        _assert_boundary_case(evaluator, loan_cents, warn - 1, MarginStatus.WARNING, 0)
    _assert_boundary_case(evaluator, loan_cents, warn, MarginStatus.HEALTHY, 0)
    _assert_boundary_case(evaluator, loan_cents, warn + extra_cents, MarginStatus.HEALTHY, 0)


def test_five_asset_precision_at_quadrillion_scale() -> None:
    """Verify all five asset classes compute exact integer haircuts at 10**15 cents."""
    base_val = _MAX_TEST_CENTS + 1
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=base_val),
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=base_val),
        CollateralPosition(symbol="IG", asset_class=AssetClass.CORP_BOND, market_value_cents=base_val),
        CollateralPosition(symbol="SPY", asset_class=AssetClass.EQUITY, market_value_cents=base_val),
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=base_val),
    )
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    snapshot = evaluator.evaluate(positions=positions, loan_cents=7 * _MAX_TEST_CENTS)
    expected_eff = (
        (base_val * 10_000) // 10_000
        + (base_val * 9_500) // 10_000
        + (base_val * 8_000) // 10_000
        + (base_val * 7_000) // 10_000
        + (base_val * 4_000) // 10_000
    )
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == 3_500_000_000_000_000
    assert snapshot.shortfall_cents == 0
    assert snapshot.status.value == MarginStatus.WARNING.value


def test_invalid_inputs_rejected() -> None:
    """Verify boundary violations on contracts and evaluator raise expected errors."""
    err_types = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    with pytest.raises(err_types):
        CollateralPosition(symbol="", asset_class=AssetClass.CASH, market_value_cents=0)
    with pytest.raises(err_types):
        CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=-1)
    with pytest.raises(err_types):
        MarginPolicyEvaluator(maintenance_bps=0, warning_buffer_bps=0)
    with pytest.raises(err_types):
        MarginPolicyEvaluator(maintenance_bps=10_001, warning_buffer_bps=0)
    with pytest.raises(err_types):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
    with pytest.raises(err_types):
        evaluator.evaluate(positions=(), loan_cents=-1)
