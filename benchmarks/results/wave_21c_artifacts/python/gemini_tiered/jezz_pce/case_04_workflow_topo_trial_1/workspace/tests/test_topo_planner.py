"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_TASK_ID_ST = st.text(
    alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789_-"),
    min_size=1,
    max_size=12,
)


def _verify_lexicographic_order(
    tasks: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    """Verify topological precedence, lexicographic tie-breaking, and layer_count."""
    dep_map: dict[str, frozenset[str]] = {t.task_id: frozenset(t.depends_on) for t in tasks}
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(plan.ordered_task_ids) == set(dep_map)
    seen: set[str] = set()
    remaining: set[str] = set(dep_map)
    depths: dict[str, int] = {}
    for chosen in plan.ordered_task_ids:
        ready = [tid for tid in remaining if dep_map[tid].issubset(seen)]
        assert ready
        assert chosen == min(ready)
        deps = dep_map[chosen]
        depths[chosen] = 1 if not deps else 1 + max(depths[d] for d in deps)
        seen.add(chosen)
        remaining.remove(chosen)
    assert plan.layer_count == max(depths.values())


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every dependency precedes its dependent with lexicographic tie-breaking."""
    task_ids = data.draw(st.lists(_TASK_ID_ST, min_size=1, max_size=12, unique=True))
    topo_order = data.draw(st.permutations(task_ids))
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(topo_order):
        prior = topo_order[:idx]
        deps = (
            ()
            if idx == 0
            else tuple(data.draw(st.lists(st.sampled_from(prior), min_size=0, max_size=min(idx, 4), unique=True)))
        )
        specs.append(TaskSpec(task_id=tid, depends_on=deps))
    shuffled = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _verify_lexicographic_order(shuffled, plan)


@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """INV-002: Cycles, unknown refs, duplicates, empty tasks, and budget overruns fail."""
    cycle_ids = data.draw(st.lists(_TASK_ID_ST, min_size=2, max_size=8, unique=True))
    cycle_specs = tuple(
        TaskSpec(task_id=tid, depends_on=(cycle_ids[(idx + 1) % len(cycle_ids)],))
        for idx, tid in enumerate(cycle_ids)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(cycle_specs, max_steps=10_000)

    chain_ids = data.draw(st.lists(_TASK_ID_ST, min_size=3, max_size=10, unique=True))
    chain_specs = tuple(
        TaskSpec(task_id=tid, depends_on=() if idx == 0 else (chain_ids[idx - 1],))
        for idx, tid in enumerate(chain_ids)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain_specs, max_steps=1)


def test_rejects_structural_input_errors() -> None:
    """Reject empty tasks, duplicate task_ids, unknown depends_on, and self-loops."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(())
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a"), TaskSpec(task_id="a")))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("missing",)),))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("a",)),))
