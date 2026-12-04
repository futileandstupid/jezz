"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import icontract
import pytest
from hypothesis import given, strategies as st

from jezz.guards import BudgetExceededError, PositiveInt
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _verify_dag_plan(tasks: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-break, and layer_count."""
    pos = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(pos) == {task.task_id for task in tasks}

    deps_map = {task.task_id: task.depends_on for task in tasks}
    for task in tasks:
        for dep in task.depends_on:
            assert pos[dep] < pos[task.task_id]

    depths: dict[str, int] = {}
    scheduled: set[str] = set()
    for tid in plan.ordered_task_ids:
        ready = [
            task.task_id
            for task in tasks
            if task.task_id not in scheduled and all(dep in scheduled for dep in task.depends_on)
        ]
        assert tid == min(ready)
        scheduled.add(tid)
        deps = deps_map[tid]
        depths[tid] = 1 if not deps else 1 + max(depths[dep] for dep in deps)

    assert plan.layer_count == max(depths.values())


def _expect_plan_rejection(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: PositiveInt = 10_000,
) -> None:
    """Assert that compiling an invalid or over-budget task graph raises an error."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(tasks, max_steps=max_steps)


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Valid DAGs yield lexicographically smallest Kahn order and valid depths."""
    node_count = data.draw(st.integers(min_value=1, max_value=10))
    id_alphabet = "abcdefghij0123456789_-"
    raw_ids = data.draw(
        st.lists(
            st.text(alphabet=id_alphabet, min_size=1, max_size=12),
            min_size=node_count,
            max_size=node_count,
            unique=True,
        )
    )
    topo_order = data.draw(st.permutations(raw_ids))
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(topo_order):
        deps = (
            tuple(data.draw(st.lists(st.sampled_from(topo_order[:idx]), max_size=min(idx, 5))))
            if idx > 0
            else ()
        )
        specs.append(TaskSpec(task_id=tid, depends_on=deps))

    shuffled_tasks = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled_tasks, max_steps=10_000)
    assert isinstance(plan, ExecutionPlan)
    _verify_dag_plan(shuffled_tasks, plan)


def test_rejects_cycles_and_budget_overrun() -> None:
    """INV-002: Reject empty graphs, duplicates, unknown deps, cycles, and budget overruns."""
    _expect_plan_rejection(())
    _expect_plan_rejection((TaskSpec(task_id="dup"), TaskSpec(task_id="dup")))
    _expect_plan_rejection((TaskSpec(task_id="a", depends_on=("missing",)),))
    _expect_plan_rejection((TaskSpec(task_id="self", depends_on=("self",)),))
    _expect_plan_rejection(
        (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
        )
    )
    _expect_plan_rejection(
        (
            TaskSpec(task_id="root"),
            TaskSpec(task_id="x", depends_on=("z",)),
            TaskSpec(task_id="y", depends_on=("x",)),
            TaskSpec(task_id="z", depends_on=("y",)),
        )
    )
    chain = (
        TaskSpec(task_id="t1"),
        TaskSpec(task_id="t2", depends_on=("t1",)),
        TaskSpec(task_id="t3", depends_on=("t2",)),
        TaskSpec(task_id="t4", depends_on=("t3",)),
    )
    _expect_plan_rejection(chain, max_steps=1)
