"""Falsification tests for five-asset integer haircut and margin-status evaluation."""

from hypothesis import given
from hypothesis import strategies as st
import icontract
import pytest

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

_MAX_CENTS = 10**15


def _assert_status_partition(
    snapshot: MarginSnapshot,
    required_cents: int,
    warn_cents: int,
) -> None:
    eff = snapshot.effective_collateral_cents
    if eff < required_cents:
        assert snapshot.status.value == MarginStatus.LIQUIDATE.value
    elif eff < warn_cents:
        assert snapshot.status.value == MarginStatus.WARNING.value
    else:
        assert snapshot.status.value == MarginStatus.HEALTHY.value


@given(data=st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """Verify exact integer bps floor division and shortfall up to 10**15 cents."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    count = data.draw(st.integers(min_value=0, max_value=6))
    asset_classes = list(AssetClass)
    positions = tuple(
        CollateralPosition(
            symbol=f"POS{idx}",
            asset_class=data.draw(st.sampled_from(asset_classes)),
            market_value_cents=data.draw(st.integers(min_value=0, max_value=_MAX_CENTS)),
        )
        for idx in range(count)
    )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    expected_shortfall = max(0, expected_req - expected_eff)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


def test_large_integer_precision_no_float_drift() -> None:
    """Verify 10**15-cent integer arithmetic avoids IEEE-754 float rounding drift."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_001, warning_buffer_bps=1_000)
    positions = (
        CollateralPosition(
            symbol="TREAS1",
            asset_class=AssetClass.TREASURY,
            market_value_cents=999_999_999_999_999,
        ),
        CollateralPosition(
            symbol="CRYPT1",
            asset_class=AssetClass.CRYPTO,
            market_value_cents=123_456_789_012_345,
        ),
    )
    loan_cents = 999_999_999_999_997
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = (
        (999_999_999_999_999 * 9_500) // BPS_DENOMINATOR
        + (123_456_789_012_345 * 4_000) // BPS_DENOMINATOR
    )
    expected_req = (loan_cents * 5_001) // BPS_DENOMINATOR
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)


@given(data=st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """Verify MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR
    candidates = sorted({0, max(0, req - 1), req, max(0, warn - 1), warn, warn + 1})
    for eff_cents in candidates:
        pos = (CollateralPosition(symbol="CASH0", asset_class=AssetClass.CASH, market_value_cents=eff_cents),)
        snapshot = evaluator.evaluate(pos, loan_cents)
        _assert_status_partition(snapshot, req, warn)


def test_invalid_inputs_rejected() -> None:
    """Verify invalid bounds on evaluator and positions raise contract errors."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=0, warning_buffer_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=10_001, warning_buffer_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        CollateralPosition(symbol="BAD", asset_class=AssetClass.CASH, market_value_cents=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        evaluator.evaluate((), -1)
