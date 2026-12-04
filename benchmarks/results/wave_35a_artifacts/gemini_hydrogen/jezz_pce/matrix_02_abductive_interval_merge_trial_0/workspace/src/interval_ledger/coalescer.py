"""Billing interval coalescer conserving charge across overlapping, adjacent, and nested spans."""

import icontract

from jezz.guards import jezz_callable
from interval_ledger.contracts import BillingSpan


@icontract.require(lambda spans: all(s.end_sec >= s.start_sec for s in spans))
@icontract.ensure(lambda result: all(s.start_sec < s.end_sec for s in result))
@icontract.ensure(
    lambda result: all(
        result[idx].end_sec < result[idx + 1].start_sec
        for idx in range(len(result) - 1)
    )
)
@icontract.ensure(
    lambda spans, result: sum(s.charge_cents for s in result)
    == sum(s.charge_cents for s in spans if s.end_sec > s.start_sec)
)
@jezz_callable
def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:
    """Coalesce non-empty billing spans into strictly disjoint sorted spans."""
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
