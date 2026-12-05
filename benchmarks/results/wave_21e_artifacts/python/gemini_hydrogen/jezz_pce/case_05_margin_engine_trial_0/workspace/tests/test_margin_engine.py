"""Falsification tests for five-asset integer haircut and margin-status policy."""

from hypothesis import given
from hypothesis import strategies as st
import icontract
import pytest

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    ASSET_COLLATERAL_BPS,
    AssetClass,
    CollateralPosition,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_MAX_CENTS = 10**15


def _build_positions(data: st.DataObject, count: int) -> tuple[CollateralPosition, ...]:
    """Draw a tuple of valid collateral positions with integer cents."""
    positions: list[CollateralPosition] = []
    for idx in range(count):
        asset_class = data.draw(st.sampled_from(list(AssetClass)))
        market_value = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
        positions.append(
            CollateralPosition(
                symbol=f"POS_{idx}",
                asset_class=asset_class,
                market_value_cents=market_value,
            )
        )
    return tuple(positions)


def _expected_status(eff: int, req: int, warn: int) -> MarginStatus:
    """Compute expected partition status for effective collateral."""
    if eff < req:
        return MarginStatus.LIQUIDATE
    if eff < warn:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


def _assert_boundary_case(
    evaluator: MarginPolicyEvaluator,
    loan_cents: int,
    eff: int,
    req: int,
    warn: int,
) -> None:
    """Verify evaluator output for a single cash-equivalent collateral level."""
    pos = CollateralPosition(
        symbol="USD_CASH",
        asset_class=AssetClass.CASH,
        market_value_cents=eff,
    )
    snapshot = evaluator.evaluate((pos,), loan_cents)
    assert snapshot.effective_collateral_cents == eff
    assert snapshot.required_margin_cents == req
    assert snapshot.shortfall_cents == max(0, req - eff)
    assert snapshot.status == _expected_status(eff, req, warn)


@given(st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """Verify INV-001: exact integer bps floor division with zero float drift."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    count = data.draw(st.integers(min_value=0, max_value=6))
    positions = _build_positions(data, count)

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)

    expected_eff = sum(
        (pos.market_value_cents * ASSET_COLLATERAL_BPS[pos.asset_class]) // 10_000
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    expected_shortfall = max(0, expected_req - expected_eff)

    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


def test_exact_integer_precision_beyond_float53() -> None:
    """Verify INV-001 at 10**15 scale where float64 arithmetic would drift."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=9_999, warning_buffer_bps=1)
    loan_cents = 10**15 - 1
    positions = (
        CollateralPosition(
            symbol="UST_10Y",
            asset_class=AssetClass.TREASURY,
            market_value_cents=10**15 - 3,
        ),
        CollateralPosition(
            symbol="BTC_SPOT",
            asset_class=AssetClass.CRYPTO,
            market_value_cents=10**15 - 7,
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = ((10**15 - 3) * 9_500) // 10_000 + ((10**15 - 7) * 4_000) // 10_000
    expected_req = ((10**15 - 1) * 9_999) // 10_000
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)


@given(st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """Verify INV-002: exact partitioning into LIQUIDATE, WARNING, and HEALTHY."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // 10_000
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000

    candidates = [0, req, warn, warn + 1, warn + 10_000]
    if req > 0:
        candidates.append(req - 1)
    if warn > req:
        candidates.append(warn - 1)

    for eff in candidates:
        _assert_boundary_case(evaluator, loan_cents, eff, req, warn)


def test_invalid_margin_inputs_rejected() -> None:
    """Verify out-of-range parameters raise validation or contract errors."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        evaluator.evaluate((), -1)
