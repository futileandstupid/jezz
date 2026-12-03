from __future__ import annotations

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    AssetClass,
    CollateralPosition,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator


def _assert_status_partition(
    evaluator: MarginPolicyEvaluator,
    loan_cents: int,
    effective_cents: int,
) -> None:
    """Verify MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    positions = (
        CollateralPosition(
            symbol="CASH_POS",
            asset_class=AssetClass.CASH,
            market_value_cents=effective_cents,
        ),
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    req = (loan_cents * evaluator.maintenance_bps) // 10_000
    warn = (
        loan_cents * (evaluator.maintenance_bps + evaluator.warning_buffer_bps)
    ) // 10_000
    if effective_cents < req:
        assert snapshot.status is MarginStatus.LIQUIDATE
        assert snapshot.shortfall_cents == req - effective_cents
        return
    if effective_cents < warn:
        assert snapshot.status is MarginStatus.WARNING
        assert snapshot.shortfall_cents == 0
        return
    assert snapshot.status is MarginStatus.HEALTHY
    assert snapshot.shortfall_cents == 0


@given(
    raw_positions=st.lists(
        st.tuples(
            st.sampled_from(list(AssetClass)),
            st.integers(min_value=0, max_value=10**15),
        ),
        min_size=0,
        max_size=8,
    ),
    loan_cents=st.integers(min_value=0, max_value=10**15),
    maintenance_bps=st.integers(min_value=1, max_value=10_000),
    warning_buffer_bps=st.integers(min_value=0, max_value=10_000),
)
def test_exact_integer_haircut_and_shortfall(
    raw_positions: list[tuple[AssetClass, int]],
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """INV-001: Exact integer bps floor division with zero float drift up to 10**15 cents."""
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
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // 10_000
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    expected_shortfall = max(0, expected_req - expected_eff)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


@given(
    loan_cents=st.integers(min_value=0, max_value=10**12),
    maintenance_bps=st.integers(min_value=1, max_value=10_000),
    warning_buffer_bps=st.integers(min_value=0, max_value=10_000),
)
def test_margin_status_boundary_transitions(
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """INV-002: MarginStatus transitions exactly at required and warning boundaries."""
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // 10_000
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    if req > 0:
        _assert_status_partition(evaluator, loan_cents, req - 1)
    _assert_status_partition(evaluator, loan_cents, req)
    if warn > req:
        _assert_status_partition(evaluator, loan_cents, warn - 1)
    _assert_status_partition(evaluator, loan_cents, warn)
    _assert_status_partition(evaluator, loan_cents, warn + 1)


def test_large_integer_precision_without_float_drift() -> None:
    """Verify 10**15 cent positions avoid float64 rounding drift."""
    positions = (
        CollateralPosition(
            symbol="UST_MAX",
            asset_class=AssetClass.TREASURY,
            market_value_cents=10**15 - 1,
        ),
        CollateralPosition(
            symbol="BTC_MAX",
            asset_class=AssetClass.CRYPTO,
            market_value_cents=10**15 - 3,
        ),
    )
    evaluator = MarginPolicyEvaluator(maintenance_bps=9_999, warning_buffer_bps=1)
    loan_cents = 10**15 - 7
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = ((10**15 - 1) * 9_500) // 10_000 + ((10**15 - 3) * 4_000) // 10_000
    expected_req = ((10**15 - 7) * 9_999) // 10_000
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)


def test_invalid_evaluator_and_position_bounds() -> None:
    """Reject out-of-range bps or negative cents."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
        evaluator.evaluate((), -1)
