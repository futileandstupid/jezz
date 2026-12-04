"""Falsification tests for the step-bounded lexicographic Kahn topological planner."""

import heapq
from typing import Final

import icontract
import pytest
from hypothesis import given, strategies as st

from jezz.guards import BudgetExceededError, LoopBudget
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS: Final = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _draw_dag_tasks(data: st.DataObject) -> tuple[TaskSpec, ...]:
    """Draw an arbitrary valid DAG of TaskSpec instances in shuffled order."""
    count = data.draw(st.integers(min_value=1, max_value=12))
    task_ids = data.draw(
        st.lists(
            st.text(
                alphabet=st.characters(min_codepoint=97, max_codepoint=122),
                min_size=1,
                max_size=8,
            ),
            min_size=count,
            max_size=count,
            unique=True,
        )
    )
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(task_ids):
        deps: tuple[str, ...] = ()
        if idx > 0:
            chosen = data.draw(
                st.lists(
                    st.sampled_from(task_ids[:idx]),
                    min_size=0,
                    max_size=min(idx, 5),
                    unique=True,
                )
            )
            deps = tuple(chosen)
        specs.append(TaskSpec(task_id=tid, depends_on=deps))
    shuffled = data.draw(st.permutations(specs))
    return tuple(shuffled)


def _assert_valid_lexicographic_plan(
    tasks: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    """Verify topological precedence, lexicographic Kahn order, and layer_count."""
    deps_map: dict[str, tuple[str, ...]] = {
        t.task_id: tuple(dict.fromkeys(t.depends_on)) for t in tasks
    }
    dependents: dict[str, list[str]] = {t.task_id: [] for t in tasks}
    indegree: dict[str, int] = {t.task_id: len(deps_map[t.task_id]) for t in tasks}
    for tid, deps in deps_map.items():
        for dep in deps:
            dependents[dep].append(tid)
    ready: list[str] = [tid for tid, deg in indegree.items() if deg == 0]
    heapq.heapify(ready)
    expected_order: list[str] = []
    budget = LoopBudget(max_steps=10_000)
    while ready:
        budget.tick()
        curr = heapq.heappop(ready)
        expected_order.append(curr)
        for nxt in dependents[curr]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(ready, nxt)
    assert plan.ordered_task_ids == tuple(expected_order)
    pos = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for tid, deps in deps_map.items():
        for dep in deps:
            assert pos[dep] < pos[tid]
    depths: dict[str, int] = {}
    for tid in expected_order:
        depths[tid] = 1 + max((depths[d] for d in deps_map[tid]), default=0)
    assert plan.layer_count == max(depths.values())


@given(data=st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every valid DAG yields the unique lexicographic Kahn order and depth."""
    tasks = _draw_dag_tasks(data)
    plan = compile_execution_plan(tasks)
    _assert_valid_lexicographic_plan(tasks, plan)


def test_lexicographic_tie_break_and_layer_count() -> None:
    """Verify deterministic tie-breaking and critical-path depth on a diamond DAG."""
    single = compile_execution_plan((TaskSpec(task_id="solo"),))
    assert single.ordered_task_ids == ("solo",)
    assert single.layer_count == 1
    tasks = (
        TaskSpec(task_id="z", depends_on=("a",)),
        TaskSpec(task_id="b"),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="m", depends_on=("b", "z")),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a", "b", "z", "m")
    assert plan.layer_count == 3


def test_rejects_cycles_and_budget_overrun() -> None:
    """INV-002: Reject empty, duplicate, unknown, cyclic, and over-budget inputs."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(())
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a"), TaskSpec(task_id="a")))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("missing",)),))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("a",)),))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(
            (
                TaskSpec(task_id="a", depends_on=("b",)),
                TaskSpec(task_id="b", depends_on=("a",)),
            )
        )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(
            (
                TaskSpec(task_id="root"),
                TaskSpec(task_id="a", depends_on=("root", "c")),
                TaskSpec(task_id="b", depends_on=("a",)),
                TaskSpec(task_id="c", depends_on=("b",)),
            )
        )
    chain = tuple(
        TaskSpec(task_id=f"t{i}", depends_on=(f"t{i - 1}",) if i > 0 else ())
        for i in range(6)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain, max_steps=1)
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a"),), max_steps=0)


@given(data=st.data())
def test_rejects_generated_cycles(data: st.DataObject) -> None:
    """INV-002: Any graph containing a directed cycle must raise an error."""
    count = data.draw(st.integers(min_value=2, max_value=8))
    task_ids = [f"n{i}" for i in range(count)]
    specs = [
        TaskSpec(
            task_id=task_ids[i],
            depends_on=(task_ids[(i - 1) % count],),
        )
        for i in range(count)
    ]
    shuffled = tuple(data.draw(st.permutations(specs)))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(shuffled)


@given(data=st.data())
def test_rejects_tight_budget(data: st.DataObject) -> None:
    """INV-002: Graphs exceeding max_steps must raise an error."""
    count = data.draw(st.integers(min_value=4, max_value=10))
    tasks = tuple(
        TaskSpec(task_id=f"k{i}", depends_on=(f"k{i - 1}",) if i > 0 else ())
        for i in range(count)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(tasks, max_steps=1)
