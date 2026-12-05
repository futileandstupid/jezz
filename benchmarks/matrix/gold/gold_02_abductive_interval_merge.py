"""Certified Gold Reference 02: Abductive nested/overlapping billing interval coalescer."""

from typing import Annotated

import icontract
from pydantic import BaseModel, Field

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedInt,
    LoopBudget,
    NonNegativeInt,
    jezz_callable,
)


class BillingSpan(BaseModel):
    """Half-open ``[start_sec, end_sec)`` metered billing interval with signed cent adjustment."""

    model_config = STRICT_FROZEN_CONFIG

    start_sec: NonNegativeInt
    end_sec: NonNegativeInt
    charge_cents: BoundedInt


type BillingSpanBatch = Annotated[
    tuple[BillingSpan, ...],
    WIRE_TUPLE_VALIDATOR,
    Field(max_length=4096),
]


@icontract.ensure(lambda prev_end, cur_end, result: result >= prev_end and result >= cur_end)
@jezz_callable
def coalesce_upper_bound(
    prev_end: NonNegativeInt,
    cur_end: NonNegativeInt,
) -> NonNegativeInt:
    """Preserve monotonically non-decreasing interval upper bound across nested sub-spans."""
    if cur_end >= prev_end:
        return cur_end
    return prev_end


@icontract.ensure(
    lambda spans, result: (
        sum(s.charge_cents for s in result)
        == sum(s.charge_cents for s in spans if s.end_sec > s.start_sec)
        and all(s.end_sec > s.start_sec for s in result)
        and all(result[idx].end_sec < result[idx + 1].start_sec for idx in range(len(result) - 1))
    )
)
@jezz_callable
def merge_billing_spans(spans: BillingSpanBatch) -> BillingSpanBatch:
    """Coalesce sorted, overlapping, adjacent, and nested non-empty ``BillingSpan``s."""
    non_empty: list[BillingSpan] = []
    filter_budget = LoopBudget(max_steps=4096)
    for item in spans:
        filter_budget.tick()
        if item.end_sec < item.start_sec:
            msg = f"Invalid reversed span [{item.start_sec}, {item.end_sec})."
            raise ValueError(msg)
        if item.end_sec > item.start_sec:
            non_empty.append(item)

    if not non_empty:
        return ()

    ordered = sorted(non_empty, key=lambda s: (s.start_sec, s.end_sec))
    merged: list[BillingSpan] = [ordered[0]]
    merge_budget = LoopBudget(max_steps=4096)
    for cur in ordered[1:]:
        merge_budget.tick()
        prev = merged[-1]
        if cur.start_sec <= prev.end_sec:
            merged[-1] = BillingSpan(
                start_sec=prev.start_sec,
                end_sec=coalesce_upper_bound(prev.end_sec, cur.end_sec),
                charge_cents=prev.charge_cents + cur.charge_cents,
            )
        else:
            merged.append(cur)
    return tuple(merged)
