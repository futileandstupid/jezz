"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import heapq

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError, LoopBudget
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _generate_valid_dag(data: st.DataObject) -> tuple[TaskSpec, ...]:
    """Generate a random valid DAG of TaskSpec nodes."""
    names = data.draw(
        st.lists(
            st.text(alphabet="abcdefghij0123456789_-", min_size=1, max_size=8),
            min_size=1,
            max_size=10,
            unique=True,
        )
    )
    topo_order = data.draw(st.permutations(names))
    specs: list[TaskSpec] = []
    for idx, task_id in enumerate(topo_order):
        if idx == 0:
            deps: tuple[str, ...] = ()
        else:
            chosen = data.draw(st.lists(st.sampled_from(topo_order[:idx]), max_size=min(idx, 4), unique=True))
            deps = tuple(chosen)
        specs.append(TaskSpec(task_id=task_id, depends_on=deps))
    return tuple(data.draw(st.permutations(specs)))


def _reference_kahn_and_layers(tasks: tuple[TaskSpec, ...]) -> tuple[tuple[str, ...], int]:
    """Compute reference lexicographically smallest Kahn order and critical-path depth."""
    deps_map: dict[str, tuple[str, ...]] = {t.task_id: t.depends_on for t in tasks}
    dependents: dict[str, list[str]] = {t.task_id: [] for t in tasks}
    in_degree: dict[str, int] = {}
    for task in tasks:
        unique_deps = set(task.depends_on)
        in_degree[task.task_id] = len(unique_deps)
        for dep in unique_deps:
            dependents[dep].append(task.task_id)
    ready: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    order: list[str] = []
    depths: dict[str, int] = {}
    budget = LoopBudget(max_steps=10_000)
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        order.append(current)
        parent_depths = [depths[dep] for dep in deps_map[current]]
        depths[current] = 1 + max(parent_depths, default=0)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready, nxt)
    return tuple(order), max(depths.values())


def _verify_dag_plan(tasks: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-break, and layer count."""
    expected_order, expected_layers = _reference_kahn_and_layers(tasks)
    assert plan.ordered_task_ids == expected_order
    assert plan.layer_count == expected_layers
    positions = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for task in tasks:
        for dep in task.depends_on:
            assert positions[dep] < positions[task.task_id]


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """Every valid DAG within max_steps yields exact lexicographic Kahn order and layer depth."""
    tasks = _generate_valid_dag(data)
    plan = compile_execution_plan(tasks, max_steps=10_000)
    _verify_dag_plan(tasks, plan)


def test_lexicographic_tiebreak_and_layers() -> None:
    """Verify deterministic tie-breaking and critical-path layer_count on known DAGs."""
    single = (TaskSpec(task_id="solo"),)
    single_plan = compile_execution_plan(single)
    assert single_plan.ordered_task_ids == ("solo",)
    assert single_plan.layer_count == 1

    diamond = (
        TaskSpec(task_id="d", depends_on=("b", "c")),
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="z"),
    )
    diamond_plan = compile_execution_plan(diamond)
    assert diamond_plan.ordered_task_ids == ("a", "b", "c", "d", "z")
    assert diamond_plan.layer_count == 3


def _expect_compile_error(tasks: tuple[TaskSpec, ...], max_steps: int = 10_000) -> None:
    """Assert that compile_execution_plan raises an expected validation or budget error."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(tasks, max_steps=max_steps)


def test_rejects_cycles_and_budget_overrun() -> None:
    """Reject empty tasks, duplicates, unknown refs, self-loops, cycles, and budget overruns."""
    _expect_compile_error(())
    _expect_compile_error((TaskSpec(task_id="a"), TaskSpec(task_id="a")))
    _expect_compile_error((TaskSpec(task_id="a", depends_on=("missing",)),))
    _expect_compile_error((TaskSpec(task_id="a", depends_on=("a",)),))
    _expect_compile_error((
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("a",)),
    ))
    _expect_compile_error((
        TaskSpec(task_id="a", depends_on=("c",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("b",)),
    ))
    chain = (
        TaskSpec(task_id="t1"),
        TaskSpec(task_id="t2", depends_on=("t1",)),
        TaskSpec(task_id="t3", depends_on=("t2",)),
        TaskSpec(task_id="t4", depends_on=("t3",)),
    )
    _expect_compile_error(chain, max_steps=1)
    _expect_compile_error(chain, max_steps=0)
    _expect_compile_error(chain, max_steps=1_000_001)
