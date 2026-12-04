"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import icontract
import pytest
from hypothesis import given, strategies as st

from jezz.guards import BudgetExceededError
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _verify_plan_invariants(
    tasks: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    """Verify topological precedence, lexicographic tie-break, and layer_count."""
    deps_map: dict[str, tuple[str, ...]] = {t.task_id: t.depends_on for t in tasks}
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(plan.ordered_task_ids) == set(deps_map.keys())

    pos: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for task in tasks:
        for dep in task.depends_on:
            assert pos[dep] < pos[task.task_id]

    emitted: set[str] = set()
    remaining: set[str] = set(deps_map.keys())
    depth: dict[str, int] = {}

    for tid in plan.ordered_task_ids:
        ready = [
            cand
            for cand in remaining
            if all(dep in emitted for dep in deps_map[cand])
        ]
        assert tid in ready
        assert tid == min(ready)
        remaining.remove(tid)
        emitted.add(tid)
        deps = deps_map[tid]
        depth[tid] = 1 if not deps else 1 + max(depth[d] for d in deps)

    assert plan.layer_count == max(depth.values())


@given(data=st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Valid DAGs yield lexicographic Kahn order and exact layer_count."""
    node_count = data.draw(st.integers(min_value=1, max_value=12))
    task_ids = data.draw(
        st.lists(
            st.text(alphabet="abcdefghij0123456789_-", min_size=1, max_size=12),
            min_size=node_count,
            max_size=node_count,
            unique=True,
        )
    )
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(task_ids):
        deps: list[str] = []
        if idx > 0:
            deps = data.draw(
                st.lists(st.sampled_from(task_ids[:idx]), max_size=idx, unique=True)
            )
        specs.append(TaskSpec(task_id=tid, depends_on=tuple(deps)))

    shuffled = data.draw(st.permutations(specs))
    tasks = tuple(shuffled)
    plan = compile_execution_plan(tasks, max_steps=10_000)
    _verify_plan_invariants(tasks, plan)


def test_lexicographic_tie_break_and_single_layer() -> None:
    """INV-001: Independent tasks have layer_count=1 and sort lexicographically."""
    tasks = (
        TaskSpec(task_id="z_task"),
        TaskSpec(task_id="a_task"),
        TaskSpec(task_id="m_task"),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a_task", "m_task", "z_task")
    assert plan.layer_count == 1
    _verify_plan_invariants(tasks, plan)


def test_rejects_cycles_and_budget_overrun() -> None:
    """INV-002: Reject empty, duplicate, unknown, cyclic, and budget-exceeding inputs."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(())

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="dup"), TaskSpec(task_id="dup")))

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("missing",)),))

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="self", depends_on=("self",)),))

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(
            (
                TaskSpec(task_id="a", depends_on=("b",)),
                TaskSpec(task_id="b", depends_on=("a",)),
            )
        )

    chain = tuple(
        TaskSpec(
            task_id=f"n{idx}",
            depends_on=() if idx == 0 else (f"n{idx - 1}",),
        )
        for idx in range(6)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain, max_steps=1)


@given(data=st.data())
def test_rejects_random_cycles(data: st.DataObject) -> None:
    """INV-002: Any graph containing a directed cycle is rejected."""
    cycle_len = data.draw(st.integers(min_value=2, max_value=8))
    ids = [f"node_{i}" for i in range(cycle_len)]
    specs = [
        TaskSpec(task_id=ids[i], depends_on=(ids[(i + 1) % cycle_len],))
        for i in range(cycle_len)
    ]
    shuffled = data.draw(st.permutations(specs))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(tuple(shuffled), max_steps=10_000)
