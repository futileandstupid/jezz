from interval_ledger.contracts import BillingSpan


def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:
    """Sort and coalesce overlapping, adjacent, and nested non-empty billing spans."""
    non_empty = [span for span in spans if span.end_sec > span.start_sec]
    if not non_empty:
        return ()

    ordered = sorted(non_empty, key=lambda span: (span.start_sec, span.end_sec))
    merged: list[BillingSpan] = [ordered[0]]

    for cur in ordered[1:]:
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
