"""Falsification tests for five-asset integer haircut and margin-status policy."""

from typing import Final

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_MAX_CENTS: Final[int] = 10**15
_VALIDATION_ERRORS: Final = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

_ASSET_CLASSES: Final = tuple(AssetClass)

_POSITION_STRATEGY = st.builds(
    CollateralPosition,
    symbol=st.text(
        alphabet=st.characters(min_codepoint=65, max_codepoint=90),
        min_size=1,
        max_size=12,
    ),
    asset_class=st.sampled_from(_ASSET_CLASSES),
    market_value_cents=st.integers(min_value=0, max_value=_MAX_CENTS),
)


def _expected_status(
    eff: int,
    req: int,
    warn: int,
) -> MarginStatus:
    if eff < req:
        return MarginStatus.LIQUIDATE
    if eff < warn:
        return MarginStatus.WARNING
    return MarginStatus.HEALTHY


def _assert_snapshot_matches(
    snapshot: MarginSnapshot,
    positions: tuple[CollateralPosition, ...],
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class]) // 10_000
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    expected_warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    expected_shortfall = max(0, expected_req - expected_eff)
    expected_stat = _expected_status(expected_eff, expected_req, expected_warn)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall
    assert snapshot.status.value == expected_stat.value


@given(
    positions=st.lists(_POSITION_STRATEGY, min_size=0, max_size=8).map(tuple),
    loan_cents=st.integers(min_value=0, max_value=_MAX_CENTS),
    maintenance_bps=st.integers(min_value=1, max_value=10_000),
    warning_buffer_bps=st.integers(min_value=0, max_value=10_000),
)
def test_exact_integer_haircut_and_shortfall(
    positions: tuple[CollateralPosition, ...],
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """INV-001: Exact integer basis-point floor division with zero float drift up to 10**15 cents."""
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    _assert_snapshot_matches(
        snapshot,
        positions,
        loan_cents,
        maintenance_bps,
        warning_buffer_bps,
    )


def test_large_integer_precision_no_float_drift() -> None:
    """Verify exact floor division when intermediate products exceed IEEE-754 float64 precision."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=9_999, warning_buffer_bps=1)
    positions = (
        CollateralPosition(
            symbol="BIG_TREASURY",
            asset_class=AssetClass.TREASURY,
            market_value_cents=10**15 - 1,
        ),
    )
    loan_cents = 10**15 - 1
    snapshot = evaluator.evaluate(positions, loan_cents)
    _assert_snapshot_matches(snapshot, positions, loan_cents, 9_999, 1)


@given(
    data=st.data(),
    loan_cents=st.integers(min_value=0, max_value=_MAX_CENTS),
    maintenance_bps=st.integers(min_value=1, max_value=10_000),
    warning_buffer_bps=st.integers(min_value=0, max_value=10_000),
)
def test_margin_status_boundary_transitions(
    data: st.DataObject,
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """INV-002: MarginStatus partitions [0, req) -> LIQUIDATE, [req, warn) -> WARNING, [warn, inf) -> HEALTHY."""
    req = (loan_cents * maintenance_bps) // 10_000
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    candidates = sorted({0, max(0, req - 1), req, max(0, warn - 1), warn, warn + 1})
    cash_cents = data.draw(
        st.one_of(
            st.sampled_from(candidates),
            st.integers(min_value=0, max_value=_MAX_CENTS),
        )
    )
    positions = (
        CollateralPosition(
            symbol="USD_CASH",
            asset_class=AssetClass.CASH,
            market_value_cents=cash_cents,
        ),
    )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    _assert_snapshot_matches(
        snapshot,
        positions,
        loan_cents,
        maintenance_bps,
        warning_buffer_bps,
    )


def test_zero_warning_buffer_skips_warning_band() -> None:
    """Verify zero warning buffer transitions directly from LIQUIDATE to HEALTHY at required margin."""
    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=0)
    loan_cents = 20_000
    liquidate_pos = (CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=9_999),)
    healthy_pos = (CollateralPosition(symbol="CASH", asset_class=AssetClass.CASH, market_value_cents=10_000),)
    assert evaluator.evaluate(liquidate_pos, loan_cents).status.value == MarginStatus.LIQUIDATE.value
    assert evaluator.evaluate(healthy_pos, loan_cents).status.value == MarginStatus.HEALTHY.value


def test_invalid_inputs_raise_validation_error() -> None:
    """Verify out-of-bounds parameters raise expected validation errors."""
    with pytest.raises(_VALIDATION_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=0)
    with pytest.raises(_VALIDATION_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=10_001)
    with pytest.raises(_VALIDATION_ERRORS):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)
    with pytest.raises(_VALIDATION_ERRORS):
        CollateralPosition(symbol="BAD", asset_class=AssetClass.CASH, market_value_cents=-1)
