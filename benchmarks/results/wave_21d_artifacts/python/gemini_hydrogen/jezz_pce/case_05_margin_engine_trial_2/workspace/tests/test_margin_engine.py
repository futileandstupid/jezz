"""Falsification tests for the integer margin engine."""

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    ASSET_CLASS_BPS,
    BPS_DENOMINATOR,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_MAX_CENTS = 10**15
_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _build_positions(data: st.DataObject, count: int) -> tuple[CollateralPosition, ...]:
    """Build a tuple of valid CollateralPosition instances from Hypothesis data."""
    asset_classes = tuple(AssetClass)
    positions: list[CollateralPosition] = []
    for idx in range(count):
        asset_class = data.draw(st.sampled_from(asset_classes))
        market_value_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
        positions.append(
            CollateralPosition(
                symbol=f"POS_{idx}",
                asset_class=asset_class,
                market_value_cents=market_value_cents,
            )
        )
    return tuple(positions)


def _assert_exact_snapshot(
    snapshot: MarginSnapshot,
    expected_eff: int,
    expected_req: int,
) -> None:
    """Verify exact integer haircut, required margin, and shortfall values."""
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == max(0, expected_req - expected_eff)


def _assert_status_partition(
    snapshot: MarginSnapshot,
    required_cents: int,
    warn_cents: int,
) -> None:
    """Verify MarginStatus partitions [0, req), [req, warn), [warn, inf)."""
    eff = snapshot.effective_collateral_cents
    if eff < required_cents:
        assert snapshot.status is MarginStatus.LIQUIDATE
        return
    if eff < warn_cents:
        assert snapshot.status is MarginStatus.WARNING
        return
    assert snapshot.status is MarginStatus.HEALTHY


@settings(max_examples=100)
@given(data=st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Exact integer basis-point floor division with zero float drift up to 10**15 cents."""
    count = data.draw(st.integers(min_value=0, max_value=8))
    positions = _build_positions(data, count)
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)

    expected_eff = sum(
        (pos.market_value_cents * ASSET_CLASS_BPS[pos.asset_class]) // BPS_DENOMINATOR
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    _assert_exact_snapshot(snapshot, expected_eff, expected_req)

    # Explicit 10**15 + 1 precision check where IEEE-754 float64 would lose low-order bits.
    high_pos = CollateralPosition(
        symbol="HIGH_PRECISION_TREASURY",
        asset_class=AssetClass.TREASURY,
        market_value_cents=10**15 + 1,
    )
    high_eval = MarginPolicyEvaluator(maintenance_bps=9_500, warning_buffer_bps=0)
    high_snap = high_eval.evaluate(positions=(high_pos,), loan_cents=10**15 + 1)
    expected_high = ((10**15 + 1) * 9_500) // BPS_DENOMINATOR
    _assert_exact_snapshot(high_snap, expected_high, expected_high)


@settings(max_examples=100)
@given(data=st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: MarginStatus partitions [0, req) -> LIQUIDATE, [req, warn) -> WARNING, [warn, inf) -> HEALTHY."""
    count = data.draw(st.integers(min_value=0, max_value=6))
    positions = _build_positions(data, count)
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=BPS_DENOMINATOR))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=BPS_DENOMINATOR))

    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions=positions, loan_cents=loan_cents)

    expected_req = (loan_cents * maintenance_bps) // BPS_DENOMINATOR
    expected_warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BPS_DENOMINATOR
    _assert_status_partition(snapshot, expected_req, expected_warn)


def test_margin_status_exact_boundaries() -> None:
    """Verify exact off-by-one boundary transitions for LIQUIDATE, WARNING, and HEALTHY."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=1_000)
    loan_cents = 10_000  # req = 5_000, warn = 6_000

    liq = evaluator.evaluate(
        positions=(CollateralPosition(symbol="C1", asset_class=AssetClass.CASH, market_value_cents=4_999),),
        loan_cents=loan_cents,
    )
    assert liq.status is MarginStatus.LIQUIDATE
    assert liq.shortfall_cents == 1

    warn_low = evaluator.evaluate(
        positions=(CollateralPosition(symbol="C2", asset_class=AssetClass.CASH, market_value_cents=5_000),),
        loan_cents=loan_cents,
    )
    assert warn_low.status is MarginStatus.WARNING
    assert warn_low.shortfall_cents == 0

    warn_high = evaluator.evaluate(
        positions=(CollateralPosition(symbol="C3", asset_class=AssetClass.CASH, market_value_cents=5_999),),
        loan_cents=loan_cents,
    )
    assert warn_high.status is MarginStatus.WARNING

    healthy = evaluator.evaluate(
        positions=(CollateralPosition(symbol="C4", asset_class=AssetClass.CASH, market_value_cents=6_000),),
        loan_cents=loan_cents,
    )
    assert healthy.status is MarginStatus.HEALTHY


def test_invalid_inputs_rejected() -> None:
    """Verify out-of-range basis points and negative monetary inputs fail validation."""
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    with pytest.raises(_EXPECTED_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=10_001)
    with pytest.raises(_EXPECTED_ERRORS):
        CollateralPosition(symbol="BAD", asset_class=AssetClass.CASH, market_value_cents=-1)
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000)
    with pytest.raises(_EXPECTED_ERRORS):
        evaluator.evaluate(positions=(), loan_cents=-1)
