"""Falsification tests for interval_ledger billing span contracts and coalescing."""

from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
import pytest

from interval_ledger.coalescer import merge_billing_spans
from interval_ledger.contracts import BillingSpan


def _verify_coalesced_invariants(
    inputs: tuple[BillingSpan, ...],
    merged: tuple[BillingSpan, ...],
) -> None:
    for span in merged:
        assert span.start_sec < span.end_sec
    for idx in range(len(merged) - 1):
        assert merged[idx].end_sec < merged[idx + 1].start_sec
    assert sum(s.charge_cents for s in merged) == sum(s.charge_cents for s in inputs)
    for span in inputs:
        if span.start_sec < span.end_sec:
            assert any(
                out.start_sec <= span.start_sec and span.end_sec <= out.end_sec
                for out in merged
            )


@given(
    raw_spans=st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=200),
            st.integers(min_value=1, max_value=100),
            st.integers(min_value=-100_000, max_value=100_000),
        ),
        min_size=0,
        max_size=30,
    )
)
def test_interval_coalescer_conserves_nested_and_adjacent(
    raw_spans: list[tuple[int, int, int]],
) -> None:
    """INV-3502: Output spans are strictly disjoint and conserve charge_cents."""
    spans = tuple(
        BillingSpan(start_sec=start, end_sec=start + duration, charge_cents=charge)
        for start, duration, charge in raw_spans
    )
    merged = merge_billing_spans(spans)
    _verify_coalesced_invariants(spans, merged)


def test_billing_span_rejects_reversed_and_negative_bounds() -> None:
    """BillingSpan must reject reversed intervals and negative timestamps."""
    with pytest.raises((ValueError, ValidationError)):
        BillingSpan(start_sec=10, end_sec=5, charge_cents=100)
    with pytest.raises((ValueError, ValidationError)):
        BillingSpan(start_sec=-1, end_sec=5, charge_cents=0)
    with pytest.raises((ValueError, ValidationError)):
        BillingSpan(start_sec=0, end_sec=-1, charge_cents=0)


def test_merge_billing_spans_adjacent_nested_and_empty_cases() -> None:
    """Verify concrete empty, adjacent, nested, and unsorted coalescing."""
    assert merge_billing_spans(()) == ()
    assert merge_billing_spans((BillingSpan(start_sec=5, end_sec=5, charge_cents=0),)) == ()

    adjacent = (
        BillingSpan(start_sec=10, end_sec=20, charge_cents=200),
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100),
    )
    assert merge_billing_spans(adjacent) == (
        BillingSpan(start_sec=0, end_sec=20, charge_cents=300),
    )

    nested_and_empty = (
        BillingSpan(start_sec=0, end_sec=30, charge_cents=100),
        BillingSpan(start_sec=15, end_sec=15, charge_cents=0),
        BillingSpan(start_sec=5, end_sec=15, charge_cents=50),
    )
    assert merge_billing_spans(nested_and_empty) == (
        BillingSpan(start_sec=0, end_sec=30, charge_cents=150),
    )


@given(
    raw_spans=st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=100),
            st.integers(min_value=0, max_value=50),
            st.integers(min_value=0, max_value=10_000),
        ),
        min_size=0,
        max_size=20,
    )
)
def test_merge_billing_spans_idempotent(
    raw_spans: list[tuple[int, int, int]],
) -> None:
    """Coalescing an already coalesced tuple is idempotent."""
    spans = tuple(
        BillingSpan(
            start_sec=start,
            end_sec=start + duration,
            charge_cents=charge if duration > 0 else 0,
        )
        for start, duration, charge in raw_spans
    )
    once = merge_billing_spans(spans)
    twice = merge_billing_spans(once)
    assert twice == once
