"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import heapq

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError, LoopBudget

from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _draw_dag_tasks(data: st.DataObject) -> tuple[TaskSpec, ...]:
    """Generate a shuffled valid DAG of TaskSpec nodes."""
    node_count = data.draw(st.integers(min_value=1, max_value=12))
    id_strategy = st.text(
        alphabet="abcdefghij0123456789_-",
        min_size=1,
        max_size=8,
    )
    topo_ids = data.draw(st.lists(id_strategy, min_size=node_count, max_size=node_count, unique=True))
    specs: list[TaskSpec] = []
    for idx, task_id in enumerate(topo_ids):
        if idx == 0:
            deps: tuple[str, ...] = ()
        else:
            dep_list = data.draw(
                st.lists(st.sampled_from(topo_ids[:idx]), min_size=0, max_size=min(idx, 4), unique=True)
            )
            deps = tuple(dep_list)
        specs.append(TaskSpec(task_id=task_id, depends_on=deps))
    shuffled = data.draw(st.permutations(specs))
    return tuple(shuffled)


def _expected_kahn_order_and_depth(tasks: tuple[TaskSpec, ...]) -> tuple[tuple[str, ...], int]:
    """Compute reference lexicographic Kahn order and critical-path depth."""
    deps_map: dict[str, tuple[str, ...]] = {
        t.task_id: tuple(dict.fromkeys(t.depends_on)) for t in tasks
    }
    indegree: dict[str, int] = {tid: len(deps) for tid, deps in deps_map.items()}
    children: dict[str, list[str]] = {t.task_id: [] for t in tasks}
    for tid, deps in deps_map.items():
        for dep in deps:
            children[dep].append(tid)
    ready: list[str] = [tid for tid, deg in indegree.items() if deg == 0]
    heapq.heapify(ready)
    depths: dict[str, int] = {}
    order: list[str] = []
    budget = LoopBudget(max_steps=len(tasks) + 1)
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        order.append(current)
        cur_deps = deps_map[current]
        depths[current] = 1 if not cur_deps else 1 + max(depths[d] for d in cur_deps)
        for child in children[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, child)
    return tuple(order), max(depths.values())


def _assert_valid_plan(tasks: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-break, and layer_count."""
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(plan.ordered_task_ids) == {t.task_id for t in tasks}
    positions = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for task in tasks:
        for dep in task.depends_on:
            assert positions[dep] < positions[task.task_id]
    expected_order, expected_depth = _expected_kahn_order_and_depth(tasks)
    assert plan.ordered_task_ids == expected_order
    assert plan.layer_count == expected_depth


@settings(max_examples=50)
@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every dependency precedes its dependent with lexicographic Kahn order."""
    tasks = _draw_dag_tasks(data)
    plan = compile_execution_plan(tasks, max_steps=10_000)
    _assert_valid_plan(tasks, plan)


def test_lexicographic_tie_break_and_depth_examples() -> None:
    """Deterministic checks for lexicographic tie-breaking and critical-path depth."""
    independent = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))
    plan_ind = compile_execution_plan(independent)
    assert plan_ind.ordered_task_ids == ("a", "b", "c")
    assert plan_ind.layer_count == 1

    diamond = (
        TaskSpec(task_id="join", depends_on=("left", "right")),
        TaskSpec(task_id="right", depends_on=("root",)),
        TaskSpec(task_id="left", depends_on=("root",)),
        TaskSpec(task_id="root"),
    )
    plan_diamond = compile_execution_plan(diamond)
    assert plan_diamond.ordered_task_ids == ("root", "left", "right", "join")
    assert plan_diamond.layer_count == 3


def test_rejects_cycles_and_budget_overrun() -> None:
    """INV-002: Reject empty tasks, duplicates, unknown deps, cycles, and budget overruns."""
    invalid_graphs: tuple[tuple[TaskSpec, ...], ...] = (
        (),
        (TaskSpec(task_id="a"), TaskSpec(task_id="a")),
        (TaskSpec(task_id="a", depends_on=("missing",)),),
        (TaskSpec(task_id="a", depends_on=("a",)),),
        (TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("a",))),
        (
            TaskSpec(task_id="root"),
            TaskSpec(task_id="a", depends_on=("root", "c")),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        ),
    )
    for graph in invalid_graphs:
        with pytest.raises(_EXPECTED_ERRORS):
            compile_execution_plan(graph)

    chain = tuple(
        TaskSpec(task_id=f"t{i}", depends_on=() if i == 0 else (f"t{i - 1}",))
        for i in range(6)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain, max_steps=1)
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain, max_steps=0)
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain, max_steps=1_000_001)


@settings(max_examples=30)
@given(st.data())
def test_rejects_arbitrary_cycles(data: st.DataObject) -> None:
    """Property check: any graph containing a directed cycle is rejected."""
    cycle_len = data.draw(st.integers(min_value=2, max_value=8))
    ids = [f"n{i}" for i in range(cycle_len)]
    specs = [
        TaskSpec(task_id=ids[i], depends_on=(ids[(i + 1) % cycle_len],))
        for i in range(cycle_len)
    ]
    shuffled = data.draw(st.permutations(specs))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(tuple(shuffled), max_steps=10_000)
