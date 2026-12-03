"""Falsification tests for the five-asset integer haircut and margin policy engine."""

from __future__ import annotations

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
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


def _assert_snapshot_invariants(
    snapshot: MarginSnapshot,
    positions: tuple[CollateralPosition, ...],
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    expected_warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR
    expected_shortfall = max(0, expected_req - expected_eff)

    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall

    if expected_eff < expected_req:
        assert snapshot.status == MarginStatus.LIQUIDATE
        return
    if expected_eff < expected_warn:
        assert snapshot.status == MarginStatus.WARNING
        return
    assert snapshot.status == MarginStatus.HEALTHY


@given(data=st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Effective collateral and required margin use exact integer floor division."""
    num_positions = data.draw(st.integers(min_value=0, max_value=8))
    positions_list: list[CollateralPosition] = []
    for idx in range(num_positions):
        asset_class = data.draw(st.sampled_from(list(AssetClass)))
        market_value = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
        positions_list.append(
            CollateralPosition(
                symbol=f"ASSET_{idx}",
                asset_class=asset_class,
                market_value_cents=market_value,
            )
        )
    positions = tuple(positions_list)
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    _assert_snapshot_invariants(
        snapshot,
        positions,
        loan_cents,
        maintenance_bps,
        warning_buffer_bps,
    )


def test_exact_integer_haircut_large_scale_and_rounding() -> None:
    """INV-001: Verify exact floor division at 10**15 cents without float drift."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_001, warning_buffer_bps=500)
    positions = (
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=_MAX_CENTS),
        CollateralPosition(symbol="UST", asset_class=AssetClass.TREASURY, market_value_cents=1),
        CollateralPosition(symbol="CORP", asset_class=AssetClass.CORP_BOND, market_value_cents=10_001),
        CollateralPosition(symbol="AAPL", asset_class=AssetClass.EQUITY, market_value_cents=3),
        CollateralPosition(symbol="BTC", asset_class=AssetClass.CRYPTO, market_value_cents=2_501),
    )
    loan_cents = _MAX_CENTS - 1
    snapshot = evaluator.evaluate(positions, loan_cents)
    _assert_snapshot_invariants(snapshot, positions, loan_cents, 5_001, 500)
    assert snapshot.effective_collateral_cents == _MAX_CENTS + 0 + 8_000 + 2 + 1_000


@given(data=st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))
    loan_cents = data.draw(st.integers(min_value=10_000, max_value=_MAX_CENTS))

    req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )

    candidate_values = [0, req, warn, warn + 1]
    if req > 0:
        candidate_values.append(req - 1)
    if warn > req:
        candidate_values.append(warn - 1)

    for eff_cents in candidate_values:
        pos = (CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=eff_cents),)
        snapshot = evaluator.evaluate(pos, loan_cents)
        _assert_snapshot_invariants(snapshot, pos, loan_cents, maintenance_bps, warning_buffer_bps)


def test_invalid_inputs_raise_domain_errors() -> None:
    """Reject out-of-range basis points and negative monetary values."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=10_001)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        evaluator.evaluate((), -1)
