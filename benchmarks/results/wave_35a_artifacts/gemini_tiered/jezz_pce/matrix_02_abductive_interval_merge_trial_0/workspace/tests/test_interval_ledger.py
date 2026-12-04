"""Falsification and invariant tests for interval_ledger."""

from hypothesis import given, strategies as st
import pytest

from interval_ledger.coalescer import merge_billing_spans
from interval_ledger.contracts import BillingSpan


def _assert_disjoint_and_conserved(
    spans: tuple[BillingSpan, ...],
    merged: tuple[BillingSpan, ...],
) -> None:
    """Verify merged spans are strictly disjoint, cover inputs, and conserve charges."""
    assert sum(span.charge_cents for span in merged) == sum(
        span.charge_cents for span in spans
    )
    for span in merged:
        assert span.start_sec < span.end_sec
    for left, right in zip(merged, merged[1:], strict=False):
        assert left.end_sec < right.start_sec
    for src in spans:
        assert any(
            out.start_sec <= src.start_sec and src.end_sec <= out.end_sec
            for out in merged
        )


@given(st.data())
def test_interval_coalescer_conserves_nested_and_adjacent(data: st.DataObject) -> None:
    """Verify INV-3502 across unsorted, nested, overlapping, and adjacent spans."""
    raw_spans = data.draw(
        st.lists(
            st.tuples(
                st.integers(min_value=0, max_value=200),
                st.integers(min_value=1, max_value=50),
                st.integers(min_value=-10_000, max_value=10_000),
            ),
            min_size=0,
            max_size=25,
        )
    )
    spans = tuple(
        BillingSpan(start_sec=start, end_sec=start + duration, charge_cents=charge)
        for start, duration, charge in raw_spans
    )
    merged = merge_billing_spans(spans)
    _assert_disjoint_and_conserved(spans, merged)


def test_nested_adjacent_and_unsorted_examples() -> None:
    """Verify deterministic coalescing of adjacent, nested, and unsorted spans."""
    assert merge_billing_spans(()) == ()

    adjacent = (
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100),
        BillingSpan(start_sec=10, end_sec=20, charge_cents=200),
    )
    assert merge_billing_spans(adjacent) == (
        BillingSpan(start_sec=0, end_sec=20, charge_cents=300),
    )

    nested = (
        BillingSpan(start_sec=0, end_sec=30, charge_cents=100),
        BillingSpan(start_sec=5, end_sec=15, charge_cents=200),
    )
    assert merge_billing_spans(nested) == (
        BillingSpan(start_sec=0, end_sec=30, charge_cents=300),
    )

    unsorted = (
        BillingSpan(start_sec=20, end_sec=30, charge_cents=50),
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100),
        BillingSpan(start_sec=5, end_sec=20, charge_cents=150),
        BillingSpan(start_sec=10, end_sec=12, charge_cents=25),
    )
    assert merge_billing_spans(unsorted) == (
        BillingSpan(start_sec=0, end_sec=30, charge_cents=325),
    )


def test_empty_intervals_ignored() -> None:
    """Verify empty spans where end_sec equals start_sec are ignored."""
    only_empty = (BillingSpan(start_sec=0, end_sec=0, charge_cents=0),)
    assert merge_billing_spans(only_empty) == ()

    mixed = (
        BillingSpan(start_sec=5, end_sec=5, charge_cents=0),
        BillingSpan(start_sec=10, end_sec=20, charge_cents=50),
    )
    assert merge_billing_spans(mixed) == (
        BillingSpan(start_sec=10, end_sec=20, charge_cents=50),
    )


def test_reversed_intervals_rejected() -> None:
    """Verify reversed and negative-bound BillingSpan inputs are rejected."""
    with pytest.raises((ValueError, TypeError)):
        BillingSpan(start_sec=10, end_sec=5, charge_cents=100)
    with pytest.raises((ValueError, TypeError)):
        BillingSpan(start_sec=-1, end_sec=5, charge_cents=100)
