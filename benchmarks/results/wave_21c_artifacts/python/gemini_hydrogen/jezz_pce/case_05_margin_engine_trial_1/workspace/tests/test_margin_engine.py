"""Falsification tests for five-asset integer haircut and margin-status policy."""

from types import MappingProxyType
from typing import Final

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_ASSET_HAIRCUT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType({
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
})

_MAX_CENTS: Final[int] = 10**15


def _assert_snapshot_invariants(
    snapshot: MarginSnapshot,
    expected_eff: int,
    expected_req: int,
    expected_warn: int,
) -> None:
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)
    if expected_eff < expected_req:
        assert snapshot.status == MarginStatus.LIQUIDATE
        return
    if expected_eff < expected_warn:
        assert snapshot.status == MarginStatus.WARNING
        return
    assert snapshot.status == MarginStatus.HEALTHY


@given(data=st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """Verify INV-001: exact integer bps floor division up to 10**15 cents."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    raw_positions = data.draw(
        st.lists(
            st.tuples(
                st.sampled_from(tuple(AssetClass)),
                st.integers(min_value=0, max_value=_MAX_CENTS),
            ),
            min_size=0,
            max_size=8,
        )
    )
    positions = tuple(
        CollateralPosition(
            symbol=f"ASSET_{idx}",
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
        (pos.market_value_cents * _ASSET_HAIRCUT_BPS[pos.asset_class]) // 10_000
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    expected_warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    _assert_snapshot_invariants(snapshot, expected_eff, expected_req, expected_warn)


def test_large_value_no_float_drift() -> None:
    """Verify exact integer arithmetic at 10**15 cents where float64 would drift."""
    value_cents = 10**15 - 1
    positions = (
        CollateralPosition(
            symbol="UST_10Y",
            asset_class=AssetClass.TREASURY,
            market_value_cents=value_cents,
        ),
    )
    evaluator = MarginPolicyEvaluator(maintenance_bps=9_999, warning_buffer_bps=1)
    snapshot = evaluator.evaluate(positions=positions, loan_cents=value_cents)
    expected_eff = (value_cents * 9_500) // 10_000
    expected_req = (value_cents * 9_999) // 10_000
    expected_warn = (value_cents * 10_000) // 10_000
    _assert_snapshot_invariants(snapshot, expected_eff, expected_req, expected_warn)


@given(
    loan_cents=st.integers(min_value=10_000, max_value=10**12),
    maintenance_bps=st.integers(min_value=1, max_value=9_000),
    warning_buffer_bps=st.integers(min_value=1, max_value=1_000),
)
def test_margin_status_boundary_transitions(
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """Verify INV-002: exact partition [0, req), [req, warn), [warn, inf)."""
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // 10_000
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    boundary_values = (max(0, req - 1), req, max(req, warn - 1), warn, warn + 1)
    for eff_cents in boundary_values:
        pos = (
            CollateralPosition(
                symbol="USD_CASH",
                asset_class=AssetClass.CASH,
                market_value_cents=eff_cents,
            ),
        )
        snapshot = evaluator.evaluate(positions=pos, loan_cents=loan_cents)
        _assert_snapshot_invariants(snapshot, eff_cents, req, warn)


def test_zero_warning_buffer_boundary() -> None:
    """Verify empty WARNING interval when warning_buffer_bps is zero."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    loan_cents = 20_000
    req = 10_000
    at_req = evaluator.evaluate(
        positions=(CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=req),),
        loan_cents=loan_cents,
    )
    assert at_req.status == MarginStatus.HEALTHY
    below_req = evaluator.evaluate(
        positions=(CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=req - 1),),
        loan_cents=loan_cents,
    )
    assert below_req.status == MarginStatus.LIQUIDATE


def test_invalid_inputs_rejected() -> None:
    """Verify out-of-range parameters raise explicit validation errors."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=0, warning_buffer_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=10_001, warning_buffer_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        CollateralPosition(symbol="BAD", asset_class=AssetClass.CASH, market_value_cents=-1)
