"""Falsification tests for five-asset integer haircut and margin-status evaluation."""

from types import MappingProxyType
from typing import Final

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from jezz.guards import BudgetExceededError
from margin_engine.contracts import AssetClass, CollateralPosition, MarginSnapshot, MarginStatus
from margin_engine.evaluator import MarginPolicyEvaluator

_HAIRCUT_BPS: Final = MappingProxyType({
    AssetClass.CASH: 10_000,
    AssetClass.TREASURY: 9_500,
    AssetClass.CORP_BOND: 8_000,
    AssetClass.EQUITY: 7_000,
    AssetClass.CRYPTO: 4_000,
})
_BPS_DENOM: Final[int] = 10_000
_MAX_CENTS: Final[int] = 10**15


def _expected_status(eff: int, req: int, warn: int) -> MarginStatus:
    if eff < req:
        return MarginStatus.LIQUIDATE
    if eff < warn:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


def _verify_snapshot(
    snapshot: MarginSnapshot,
    positions: tuple[CollateralPosition, ...],
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    expected_eff = sum(
        (pos.market_value_cents * _HAIRCUT_BPS[pos.asset_class]) // _BPS_DENOM
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // _BPS_DENOM
    expected_warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // _BPS_DENOM
    expected_shortfall = max(0, expected_req - expected_eff)
    expected_status = _expected_status(expected_eff, expected_req, expected_warn)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall
    assert snapshot.status.value == expected_status.value


@given(st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """Verify exact integer bps floor division without float drift up to 10**15 cents."""
    asset_classes = tuple(AssetClass)
    count = data.draw(st.integers(min_value=0, max_value=8))
    positions = tuple(
        CollateralPosition(
            symbol=f"ASSET_{idx}",
            asset_class=data.draw(st.sampled_from(asset_classes)),
            market_value_cents=data.draw(st.integers(min_value=0, max_value=_MAX_CENTS)),
        )
        for idx in range(count)
    )
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=_BPS_DENOM))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=_BPS_DENOM))
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    _verify_snapshot(snapshot, positions, loan_cents, maintenance_bps, warning_buffer_bps)


@given(st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """Verify MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=_BPS_DENOM))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=_BPS_DENOM))
    req = (loan_cents * maintenance_bps) // _BPS_DENOM
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // _BPS_DENOM
    candidates = [0, req, req + 1, warn, warn + 1]
    if req > 0:
        candidates.append(req - 1)
    if warn > 0:
        candidates.append(warn - 1)
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    for cash_cents in candidates:
        positions = (
            CollateralPosition(
                symbol="USD",
                asset_class=AssetClass.CASH,
                market_value_cents=cash_cents,
            ),
        )
        snapshot = evaluator.evaluate(positions, loan_cents)
        expected = _expected_status(cash_cents, req, warn)
        assert snapshot.status.value == expected.value


def test_invalid_margin_inputs_rejected() -> None:
    """Verify invalid bounds on evaluator and positions raise validation errors."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        evaluator.evaluate((), -1)
