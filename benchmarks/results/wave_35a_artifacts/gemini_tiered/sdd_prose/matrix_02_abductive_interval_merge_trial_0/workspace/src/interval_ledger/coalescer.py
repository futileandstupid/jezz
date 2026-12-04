"""Legacy buggy billing interval coalescer with adjacent-boundary and nested-span defects."""

from interval_ledger.contracts import BillingSpan


def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:
    if not spans:
        return ()
    out = [spans[0]]
    for cur in spans[1:]:
        prev = out[-1]
        if cur.start_sec < prev.end_sec:
            out[-1] = BillingSpan(
                start_sec=prev.start_sec,
                end_sec=cur.end_sec,
                charge_cents=prev.charge_cents + cur.charge_cents,
            )
        else:
            out.append(cur)
    return tuple(out)
