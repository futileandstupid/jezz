"""Billing interval coalescer that merges overlapping, adjacent, and nested spans."""

import icontract

from interval_ledger.contracts import BillingSpan
from jezz.guards import jezz_callable


@icontract.ensure(
    lambda spans, result: (
        sum(span.charge_cents for span in result)
        == sum(span.charge_cents for span in spans if span.end_sec > span.start_sec)
    ),
    description="Output spans must conserve total charge_cents across non-empty inputs.",
)
@icontract.ensure(
    lambda result: all(span.start_sec < span.end_sec for span in result),
    description="Output spans must be non-empty.",
)
@icontract.ensure(
    lambda result: all(
        left.end_sec < right.start_sec
        for left, right in zip(result, result[1:], strict=False)
    ),
    description="Output spans must be strictly disjoint and sorted.",
)
@jezz_callable
def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:
    """Coalesce overlapping, adjacent, and nested non-empty billing spans."""
    non_empty = sorted(
        (span for span in spans if span.end_sec > span.start_sec),
        key=lambda span: (span.start_sec, span.end_sec),
    )
    if not non_empty:
        return ()

    merged: list[BillingSpan] = [non_empty[0]]
    for cur in non_empty[1:]:
        prev = merged[-1]
        if cur.start_sec <= prev.end_sec:
            merged[-1] = BillingSpan(
                start_sec=prev.start_sec,
                end_sec=max(prev.end_sec, cur.end_sec),
                charge_cents=prev.charge_cents + cur.charge_cents,
            )
        else:
            merged.append(cur)
    return tuple(merged)
