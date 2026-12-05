"""Falsification and boundary tests for the five-asset margin policy engine."""

from hypothesis import example, given, strategies as st
import icontract
import pytest

from jezz.guards import BudgetExceededError
from margin_engine.contracts import (
    ASSET_HAIRCUT_BPS,
    BASIS_POINTS_SCALE,
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_MAX_TEST_CENTS = 10**15
_ASSET_CLASS_STRATEGY = st.sampled_from(tuple(AssetClass))
_CENTS_STRATEGY = st.integers(min_value=0, max_value=_MAX_TEST_CENTS)
_MAINTENANCE_BPS_STRATEGY = st.integers(min_value=1, max_value=BASIS_POINTS_SCALE)
_WARNING_BUFFER_BPS_STRATEGY = st.integers(min_value=0, max_value=BASIS_POINTS_SCALE)


def _assert_cash_status(
    evaluator: MarginPolicyEvaluator,
    loan_cents: int,
    effective_cents: int,
    expected_status: MarginStatus,
) -> None:
    """Assert the evaluated status for an exact-value cash collateral probe."""
    probe = (
        CollateralPosition(
            symbol="cash_probe",
            asset_class=AssetClass.CASH,
            market_value_cents=effective_cents,
        ),
    )
    snapshot = evaluator.evaluate(probe, loan_cents)
    assert snapshot.effective_collateral_cents == effective_cents
    assert snapshot.status == expected_status
    assert snapshot.status.value == expected_status.value


@given(
    position_specs=st.lists(
        st.tuples(_ASSET_CLASS_STRATEGY, _CENTS_STRATEGY),
        min_size=0,
        max_size=12,
    ),
    loan_cents=_CENTS_STRATEGY,
    maintenance_bps=_MAINTENANCE_BPS_STRATEGY,
    warning_buffer_bps=_WARNING_BUFFER_BPS_STRATEGY,
)
@example(
    position_specs=[
        (AssetClass.TREASURY, 999_999_999_999_999),
        (AssetClass.CRYPTO, 123_456_789_012_347),
    ],
    loan_cents=999_999_999_999_999,
    maintenance_bps=8_753,
    warning_buffer_bps=1_247,
)
def test_exact_integer_haircut_and_shortfall(
    position_specs: list[tuple[AssetClass, int]],
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """Verify exact integer basis-point floor division with zero float drift."""
    positions = tuple(
        CollateralPosition(
            symbol=f"pos_{idx}",
            asset_class=asset_class,
            market_value_cents=market_value_cents,
        )
        for idx, (asset_class, market_value_cents) in enumerate(position_specs)
    )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(positions, loan_cents)
    expected_eff = sum(
        (pos.market_value_cents * ASSET_HAIRCUT_BPS[pos.asset_class])
        // BASIS_POINTS_SCALE
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // BASIS_POINTS_SCALE
    expected_shortfall = max(0, expected_req - expected_eff)

    assert isinstance(snapshot, MarginSnapshot)
    assert snapshot.effective_collateral_cents == expected_eff
    assert snapshot.required_margin_cents == expected_req
    assert snapshot.shortfall_cents == expected_shortfall


@given(
    loan_cents=st.integers(min_value=0, max_value=10**12),
    maintenance_bps=_MAINTENANCE_BPS_STRATEGY,
    warning_buffer_bps=_WARNING_BUFFER_BPS_STRATEGY,
)
@example(loan_cents=10_000, maintenance_bps=5_000, warning_buffer_bps=1_000)
@example(loan_cents=10_000, maintenance_bps=5_000, warning_buffer_bps=0)
@example(loan_cents=0, maintenance_bps=5_000, warning_buffer_bps=1_000)
def test_margin_status_boundary_transitions(
    loan_cents: int,
    maintenance_bps: int,
    warning_buffer_bps: int,
) -> None:
    """Verify exact status partition boundaries across LIQUIDATE, WARNING, and HEALTHY."""
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req = (loan_cents * maintenance_bps) // BASIS_POINTS_SCALE
    warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // BASIS_POINTS_SCALE

    if req > 0:
        _assert_cash_status(evaluator, loan_cents, req - 1, MarginStatus.LIQUIDATE)

    if req < warn:
        _assert_cash_status(evaluator, loan_cents, req, MarginStatus.WARNING)
        _assert_cash_status(evaluator, loan_cents, warn - 1, MarginStatus.WARNING)
    else:
        _assert_cash_status(evaluator, loan_cents, req, MarginStatus.HEALTHY)

    _assert_cash_status(evaluator, loan_cents, warn, MarginStatus.HEALTHY)
    _assert_cash_status(evaluator, loan_cents, warn + 1, MarginStatus.HEALTHY)


def test_invalid_inputs_rejected() -> None:
    """Verify out-of-range basis points and negative values raise validation errors."""
    expected_errors = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

    with pytest.raises(expected_errors):
        MarginPolicyEvaluator(maintenance_bps=0, warning_buffer_bps=0)

    with pytest.raises(expected_errors):
        MarginPolicyEvaluator(maintenance_bps=10_001, warning_buffer_bps=0)

    with pytest.raises(expected_errors):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=-1)

    with pytest.raises(expected_errors):
        MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=10_001)

    evaluator = MarginPolicyEvaluator(maintenance_bps=5_000, warning_buffer_bps=500)
    with pytest.raises(expected_errors):
        evaluator.evaluate((), -1)

    with pytest.raises(expected_errors):
        CollateralPosition(
            symbol="neg_pos",
            asset_class=AssetClass.CASH,
            market_value_cents=-1,
        )
