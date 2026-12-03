"""Falsification tests for five-asset integer haircut and margin-status evaluator."""

from typing import Final

import icontract
import pytest
from hypothesis import example, given, strategies as st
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

_MAX_CENTS: Final[int] = 10**15
_EXPECTED_ERRORS: Final = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

_ASSET_CLASSES: Final = st.sampled_from(tuple(AssetClass))
_POSITION_SPECS: Final = st.lists(
    st.tuples(_ASSET_CLASSES, st.integers(min_value=0, max_value=_MAX_CENTS)),
    min_size=0,
    max_size=16,
)


def _verify_status_at_cash(
    evaluator: MarginPolicyEvaluator,
    loan_cents: int,
    cash_cents: int,
    expected_status: MarginStatus,
    expected_shortfall: int,
) -> None:
    """Evaluate a single cash position and assert status and shortfall."""
    positions = (
        CollateralPosition(
            symbol="CASH-USD",
            asset_class=AssetClass.CASH,
            market_value_cents=cash_cents,
        ),
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)
    assert snapshot.effective_collateral_cents == cash_cents
    assert snapshot.status == expected_status
    assert snapshot.shortfall_cents == expected_shortfall


@given(
    positions_spec=_POSITION_SPECS,
    loan_cents=st.integers(min_value=0, max_value=_MAX_CENTS),
    maintenance_bps=st.integers(min_value=1, max_value=BPS_DENOMINATOR),
    warning_buffer_bps=st.integers(min_value=0, max_value=BPS_DENOMINATOR),
)
@example(
    positions_spec=[(AssetClass.TREASURY, _MAX_CENTS - 1), (AssetClass.CRYPTO, _MAX_CENTS)],
    loan_cents=_MAX_CENTS - 1,
    maintenance_bps=9_501,
    warning_buffer_bps=0,
)
def test_exact_integer_haircut_and_shortfall(
    positions_spec: list[tuple[AssetClass, int]],
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """INV-001: Effective collateral and required margin use exact integer floor division."""
    positions = tuple(
        CollateralPosition(
            symbol=f"POS-{idx}",
            asset_class=asset_class,
            market_value_cents=market_value_cents,
        )
        for idx, (asset_class, market_value_cents) in enumerate(positions_spec)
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
    assert isinstance(snapshot, MarginSnapshot)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


@given(
    loan_cents=st.integers(min_value=0, max_value=_MAX_CENTS),
    maintenance_bps=st.integers(min_value=1, max_value=BPS_DENOMINATOR),
    warning_buffer_bps=st.integers(min_value=0, max_value=BPS_DENOMINATOR),
)
@example(loan_cents=100_000, maintenance_bps=5_000, warning_buffer_bps=0)
@example(loan_cents=100_000, maintenance_bps=5_000, warning_buffer_bps=1_000)
def test_margin_status_boundary_transitions(
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """INV-002: MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR
    if req > 0:
        _verify_status_at_cash(evaluator, loan_cents, req - 1, MarginStatus.LIQUIDATE, 1)
    at_req_status = MarginStatus.WARNING if req < warn else MarginStatus.HEALTHY
    _verify_status_at_cash(evaluator, loan_cents, req, at_req_status, 0)
    if warn > req:
        _verify_status_at_cash(evaluator, loan_cents, warn - 1, MarginStatus.WARNING, 0)
    _verify_status_at_cash(evaluator, loan_cents, warn, MarginStatus.HEALTHY, 0)
    _verify_status_at_cash(evaluator, loan_cents, warn + 1, MarginStatus.HEALTHY, 0)


def test_invalid_inputs_rejected() -> None:
    """Verify invalid basis points and negative monetary amounts are rejected."""
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    with pytest.raises(_EXPECTED_ERRORS):
        CollateralPosition(symbol="BAD", asset_class=AssetClass.CASH, market_value_cents=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    with pytest.raises(_EXPECTED_ERRORS):
        evaluator.evaluate(positions=(), loan_cents=-1)
