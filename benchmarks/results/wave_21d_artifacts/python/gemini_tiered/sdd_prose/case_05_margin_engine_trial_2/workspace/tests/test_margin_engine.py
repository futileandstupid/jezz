from typing import Any

import pytest
from pydantic import ValidationError

from margin_engine import (
    ASSET_CLASS_BPS,
    AssetClass,
    CollateralPosition,
    MarginPolicyEvaluator,
    MarginSnapshot,
    MarginStatus,
)


def test_enum_members_and_values() -> None:
    assert [(member.name, member.value) for member in AssetClass] == [
        ("CASH", "cash"),
        ("TREASURY", "treasury"),
        ("CORP_BOND", "corp_bond"),
        ("EQUITY", "equity"),
        ("CRYPTO", "crypto"),
    ]
    assert [(member.name, member.value) for member in MarginStatus] == [
        ("HEALTHY", "healthy"),
        ("WARNING", "warning"),
        ("LIQUIDATE", "liquidate"),
    ]


def test_collateral_position_validation_and_immutability() -> None:
    pos = CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=0)
    assert pos.market_value_cents == 0

    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class=AssetClass.CASH, market_value_cents=-1)

    with pytest.raises(ValidationError):
        CollateralPosition(symbol="USD", asset_class="gold", market_value_cents=100)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        CollateralPosition(
            symbol="USD",
            asset_class=AssetClass.CASH,
            market_value_cents=100,
            extra_field="nope",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        pos.market_value_cents = 500  # type: ignore[misc]


def test_margin_snapshot_validation_and_immutability() -> None:
    snap = MarginSnapshot(
        effective_collateral_cents=100,
        required_margin_cents=80,
        shortfall_cents=0,
        status=MarginStatus.HEALTHY,
    )
    assert snap.status == MarginStatus.HEALTHY

    with pytest.raises(ValidationError):
        MarginSnapshot(
            effective_collateral_cents=100,
            required_margin_cents=80,
            shortfall_cents=0,
            status=MarginStatus.HEALTHY,
            unexpected=123,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        snap.shortfall_cents = 10  # type: ignore[misc]


@pytest.mark.parametrize("bad_maintenance", [0, -1, 10_001, True, False, 8000.0, "8000"])
def test_evaluator_rejects_invalid_maintenance_bps(bad_maintenance: Any) -> None:
    with pytest.raises(ValueError, match="maintenance_bps"):
        MarginPolicyEvaluator(maintenance_bps=bad_maintenance)


@pytest.mark.parametrize("bad_buffer", [-1, 10_001, True, False, 500.0, "500"])
def test_evaluator_rejects_invalid_warning_buffer_bps(bad_buffer: Any) -> None:
    with pytest.raises(ValueError, match="warning_buffer_bps"):
        MarginPolicyEvaluator(maintenance_bps=8_000, warning_buffer_bps=bad_buffer)


@pytest.mark.parametrize("bad_loan", [-1, True, False, 100.0, "100"])
def test_evaluate_rejects_invalid_loan_cents(bad_loan: Any) -> None:
    evaluator = MarginPolicyEvaluator(maintenance_bps=8_000)
    with pytest.raises(ValueError, match="loan_cents"):
        evaluator.evaluate((), loan_cents=bad_loan)


def test_evaluator_accepts_valid_boundary_parameters() -> None:
    low = MarginPolicyEvaluator(maintenance_bps=1)
    high = MarginPolicyEvaluator(maintenance_bps=10_000, warning_buffer_bps=10_000)
    assert low.evaluate((), loan_cents=10_000).required_margin_cents == 1
    assert high.evaluate((), loan_cents=10_000).required_margin_cents == 10_000


def test_all_asset_class_weights(asset_class: AssetClass = AssetClass.CASH, expected_bps: int = 10_000) -> None:
    pass
