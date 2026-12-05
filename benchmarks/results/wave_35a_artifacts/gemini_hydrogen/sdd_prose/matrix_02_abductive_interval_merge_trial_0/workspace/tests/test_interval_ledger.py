import pytest
from pydantic import ValidationError

from interval_ledger.coalescer import merge_billing_spans
from interval_ledger.contracts import BillingSpan


def test_billing_span_valid_instances() -> None:
    span = BillingSpan(start_sec=0, end_sec=10, charge_cents=100)
    assert span.start_sec == 0
    assert span.end_sec == 10
    assert span.charge_cents == 100

    zero_length = BillingSpan(start_sec=5, end_sec=5, charge_cents=0)
    assert zero_length.start_sec == 5
    assert zero_length.end_sec == 5


def test_billing_span_rejects_negative_timestamps() -> None:
    with pytest.raises(ValidationError) as exc_start:
        BillingSpan(start_sec=-1, end_sec=10, charge_cents=50)
    assert isinstance(exc_start.value, ValueError)

    with pytest.raises(ValidationError) as exc_end:
        BillingSpan(start_sec=0, end_sec=-5, charge_cents=50)
    assert isinstance(exc_end.value, ValueError)


def test_billing_span_rejects_reversed_interval() -> None:
    with pytest.raises(ValidationError) as exc_info:
        BillingSpan(start_sec=20, end_sec=10, charge_cents=100)
    assert isinstance(exc_info.value, ValueError)
    assert "end_sec" in str(exc_info.value)


def test_billing_span_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100, unexpected="bad")  # type: ignore[call-arg]


def test_merge_billing_spans_empty_input() -> None:
    assert merge_billing_spans(()) == ()


def test_merge_billing_spans_only_empty_intervals() -> None:
    spans = (
        BillingSpan(start_sec=0, end_sec=0, charge_cents=0),
        BillingSpan(start_sec=5, end_sec=5, charge_cents=15),
    )
    assert merge_billing_spans(spans) == ()


def test_merge_billing_spans_ignores_empty_intervals_mixed() -> None:
    spans = (
        BillingSpan(start_sec=5, end_sec=5, charge_cents=10),
        BillingSpan(start_sec=10, end_sec=20, charge_cents=200),
        BillingSpan(start_sec=30, end_sec=30, charge_cents=0),
    )
    assert merge_billing_spans(spans) == (
        BillingSpan(start_sec=10, end_sec=20, charge_cents=200),
    )


def test_merge_billing_spans_adjacent_intervals() -> None:
    spans = (
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100),
        BillingSpan(start_sec=10, end_sec=25, charge_cents=150),
    )
    assert merge_billing_spans(spans) == (
        BillingSpan(start_sec=0, end_sec=25, charge_cents=250),
    )


def test_merge_billing_spans_overlapping_intervals() -> None:
    spans = (
        BillingSpan(start_sec=0, end_sec=15, charge_cents=100),
        BillingSpan(start_sec=10, end_sec=25, charge_cents=150),
    )
    assert merge_billing_spans(spans) == (
        BillingSpan(start_sec=0, end_sec=25, charge_cents=250),
    )


def test_merge_billing_spans_nested_interval_no_shrink() -> None:
    spans = (
        BillingSpan(start_sec=0, end_sec=50, charge_cents=500),
        BillingSpan(start_sec=10, end_sec=30, charge_cents=200),
    )
    assert merge_billing_spans(spans) == (
        BillingSpan(start_sec=0, end_sec=50, charge_cents=700),
    )


def test_merge_billing_spans_disjoint_intervals() -> None:
    spans = (
        BillingSpan(start_sec=20, end_sec=30, charge_cents=200),
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100),
    )
    assert merge_billing_spans(spans) == (
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100),
        BillingSpan(start_sec=20, end_sec=30, charge_cents=200),
    )


def test_merge_billing_spans_unsorted_mixed_and_cent_conservation() -> None:
    spans = (
        BillingSpan(start_sec=30, end_sec=40, charge_cents=40),
        BillingSpan(start_sec=0, end_sec=15, charge_cents=15),
        BillingSpan(start_sec=15, end_sec=25, charge_cents=25),
        BillingSpan(start_sec=5, end_sec=10, charge_cents=10),
    )
    result = merge_billing_spans(spans)
    assert result == (
        BillingSpan(start_sec=0, end_sec=25, charge_cents=50),
        BillingSpan(start_sec=30, end_sec=40, charge_cents=40),
    )
    assert sum(span.charge_cents for span in result) == 90
    assert sum(span.charge_cents for span in result) == sum(
        span.charge_cents for span in spans if span.end_sec > span.start_sec
    )
