"""Falsification tests for the five-asset integer haircut and margin engine."""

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

_MAX_CENTS: int = 10**15

_ASSET_CLASSES: tuple[AssetClass, ...] = (
    AssetClass.CASH,
    AssetClass.TREASURY,
    AssetClass.CORP_BOND,
    AssetClass.EQUITY,
    AssetClass.CRYPTO,
)


def _assert_exact_snapshot(
    snapshot: MarginSnapshot,
    positions: tuple[CollateralPosition, ...],
    loan_cents: int,
    maintenance_bps: int,
) -> None:
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    expected_shortfall = max(0, expected_req - expected_eff)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


@given(data=st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer bps floor division with zero float drift up to 10**15 cents."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    count = data.draw(st.integers(min_value=0, max_value=8))
    built: list[CollateralPosition] = []
    for idx in range(count):
        asset_class = data.draw(st.sampled_from(_ASSET_CLASSES))
        value_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
        built.append(
            CollateralPosition(
                symbol=f"POS_{idx}",
                asset_class=asset_class,
                market_value_cents=value_cents,
            )
        )
    positions = tuple(built)

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)
    _assert_exact_snapshot(snapshot, positions, loan_cents, maintenance_bps)


def test_large_integer_precision_without_float_drift() -> None:
    """INV-001: Verify 10**15-scale cents avoid IEEE-754 float64 rounding errors."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=9_500, warning_buffer_bps=500)
    positions = (
        CollateralPosition(
            symbol="UST_BIG",
            asset_class=AssetClass.TREASURY,
            market_value_cents=_MAX_CENTS - 1,
        ),
    )
    loan_cents = _MAX_CENTS - 3
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)
    _assert_exact_snapshot(snapshot, positions, loan_cents, 9_500)


def _assert_status_at_cash_level(
    evaluator: MarginPolicyEvaluator,
    cash_cents: int,
    loan_cents: int,
    expected_status: MarginStatus,
    expected_shortfall: int,
) -> None:
    positions = (
        CollateralPosition(
            symbol="USD_CASH",
            asset_class=AssetClass.CASH,
            market_value_cents=cash_cents,
        ),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)
    assert snapshot.status == expected_status
    assert snapshot.shortfall_cents == expected_shortfall


@given(data=st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: Partition [0, req)->LIQUIDATE, [req, warn)->WARNING, [warn, inf)->HEALTHY."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR

    if req > 0:
        _assert_status_at_cash_level(evaluator, 0, loan_cents, MarginStatus.LIQUIDATE, req)
        _assert_status_at_cash_level(evaluator, req - 1, loan_cents, MarginStatus.LIQUIDATE, 1)

    if warn > req:
        _assert_status_at_cash_level(evaluator, req, loan_cents, MarginStatus.WARNING, 0)
        _assert_status_at_cash_level(evaluator, warn - 1, loan_cents, MarginStatus.WARNING, 0)

    _assert_status_at_cash_level(evaluator, warn, loan_cents, MarginStatus.HEALTHY, 0)
    _assert_status_at_cash_level(evaluator, warn + 1, loan_cents, MarginStatus.HEALTHY, 0)


@pytest.mark.parametrize(
    ("maintenance_bps", "warning_buffer_bps"),
    [
        (0, 0),
        (-1, 0),
        (10_001, 0),
        (5_000, -1),
        (5_000, 10_001),
    ],
)
def test_invalid_evaluator_parameters_rejected(
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """Reject out-of-range basis-point configuration."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(
            maintenance_bps=maintenance_bps,
            warning_buffer_bps=warning_buffer_bps,
        )


def test_negative_loan_and_position_rejected() -> None:
    """Reject negative loan or collateral values."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        evaluator.evaluate(positions=(), loan_cents=-1)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        CollateralPosition(
            symbol="BAD",
            asset_class=AssetClass.CASH,
            market_value_cents=-1,
        )
