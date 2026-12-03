"""Falsification tests for five-asset integer haircut and margin-status policy."""

from types import MappingProxyType
from typing import Final

from hypothesis import given, strategies as st

from margin_engine.contracts import (
    AssetClass,
    CollateralPosition,
    MarginSnapshot,
    MarginStatus,
)
from margin_engine.evaluator import MarginPolicyEvaluator

_HAIRCUT_BPS: Final[MappingProxyType[AssetClass, int]] = MappingProxyType(
    {
        AssetClass.CASH: 10_000,
        AssetClass.TREASURY: 9_500,
        AssetClass.CORP_BOND: 8_000,
        AssetClass.EQUITY: 7_000,
        AssetClass.CRYPTO: 4_000,
    }
)
_MAX_CENTS: Final[int] = 10**15


def _assert_snapshot_invariants(
    snapshot: MarginSnapshot,
    eff_cents: int,
    req_cents: int,
    warn_cents: int,
) -> None:
    """Verify exact snapshot fields and status partition invariants."""
    assert snapshot.effective_collateral_cents == eff_cents
    assert snapshot.required_margin_cents == req_cents
    assert snapshot.shortfall_cents == max(0, req_cents - eff_cents)
    if eff_cents < req_cents:
        assert snapshot.status == MarginStatus.LIQUIDATE
        return
    if eff_cents < warn_cents:
        assert snapshot.status == MarginStatus.WARNING
        return
    assert snapshot.status == MarginStatus.HEALTHY


@given(st.data())
def test_exact_integer_haircut_and_shortfall(data: st.DataObject) -> None:
    """INV-001: Effective collateral and required margin use exact integer bps floor division."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
    n_positions = data.draw(st.integers(min_value=0, max_value=6))
    positions: list[CollateralPosition] = []
    for idx in range(n_positions):
        asset_class = data.draw(st.sampled_from(tuple(AssetClass)))
        market_value_cents = data.draw(st.integers(min_value=0, max_value=_MAX_CENTS))
        positions.append(
            CollateralPosition(
                symbol=f"POS_{idx}",
                asset_class=asset_class,
                market_value_cents=market_value_cents,
            )
        )
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    snapshot = evaluator.evaluate(tuple(positions), loan_cents)
    expected_eff = sum(
        (pos.market_value_cents * _HAIRCUT_BPS[pos.asset_class]) // 10_000
        for pos in positions
    )
    expected_req = (loan_cents * maintenance_bps) // 10_000
    expected_warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    _assert_snapshot_invariants(snapshot, expected_eff, expected_req, expected_warn)


@given(st.data())
def test_margin_status_boundary_transitions(data: st.DataObject) -> None:
    """INV-002: MarginStatus partitions [0, req), [req, warn), and [warn, inf)."""
    maintenance_bps = data.draw(st.integers(min_value=1, max_value=10_000))
    warning_buffer_bps = data.draw(st.integers(min_value=0, max_value=10_000))
    loan_cents = data.draw(st.integers(min_value=0, max_value=10**12))
    evaluator = MarginPolicyEvaluator(
        maintenance_bps=maintenance_bps,
        warning_buffer_bps=warning_buffer_bps,
    )
    req_cents = (loan_cents * maintenance_bps) // 10_000
    warn_cents = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000
    boundary_targets = (
        0,
        max(0, req_cents - 1),
        req_cents,
        max(0, warn_cents - 1),
        warn_cents,
        warn_cents + 1,
    )
    for eff_target in boundary_targets:
        positions = (
            CollateralPosition(
                symbol="CASH_BOUNDARY",
                asset_class=AssetClass.CASH,
                market_value_cents=eff_target,
            ),
        )
        snapshot = evaluator.evaluate(positions, loan_cents)
        _assert_snapshot_invariants(snapshot, eff_target, req_cents, warn_cents)


def test_five_asset_haircuts_no_float_drift() -> None:
    """Verify all five asset classes at 10**15 - 1 cents with zero float precision drift."""
    high_val = _MAX_CENTS - 1
    positions = tuple(
        CollateralPosition(
            symbol=asset_class.value.upper(),
            asset_class=asset_class,
            market_value_cents=high_val,
        )
        for asset_class in AssetClass
    )
    evaluator = MarginPolicyEvaluator(maintenance_bps=9_999, warning_buffer_bps=1)
    snapshot = evaluator.evaluate(positions, high_val)
    expected_eff = sum((high_val * _HAIRCUT_BPS[ac]) // 10_000 for ac in AssetClass)
    expected_req = (high_val * 9_999) // 10_000
    expected_warn = (high_val * 10_000) // 10_000
    _assert_snapshot_invariants(snapshot, expected_eff, expected_req, expected_warn)
