import heapq

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.guards import BudgetExceededError
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_ERROR_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _verify_lexicographic_plan(tasks: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic Kahn order, and critical-path depth."""
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(plan.ordered_task_ids) == {task.task_id for task in tasks}
    pos: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for task in tasks:
        for dep in task.depends_on:
            assert pos[dep] < pos[task.task_id]
    indeg: dict[str, int] = {task.task_id: len(set(task.depends_on)) for task in tasks}
    adj: dict[str, list[str]] = {task.task_id: [] for task in tasks}
    for task in tasks:
        for dep in set(task.depends_on):
            adj[dep].append(task.task_id)
    heap: list[str] = [tid for tid, deg in indeg.items() if deg == 0]
    heapq.heapify(heap)
    expected: list[str] = []
    for _ in range(len(tasks)):
        cur = heapq.heappop(heap)
        expected.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                heapq.heappush(heap, nxt)
    assert plan.ordered_task_ids == tuple(expected)
    task_map: dict[str, TaskSpec] = {task.task_id: task for task in tasks}
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        deps = task_map[tid].depends_on
        depths[tid] = 1 if not deps else 1 + max(depths[d] for d in deps)
    assert plan.layer_count == max(depths.values())


def _expect_plan_error(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> None:
    """Assert that compile_execution_plan rejects invalid input or budget overrun."""
    with pytest.raises(_ERROR_TYPES):
        compile_execution_plan(tasks, max_steps=max_steps)


@given(st.data())
@settings(max_examples=50)
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """Every valid DAG produces a lexicographic Kahn order with exact critical-path depth."""
    node_ids = data.draw(
        st.lists(
            st.text(alphabet="abcdefghij0123456789_-", min_size=1, max_size=12),
            min_size=1,
            max_size=12,
            unique=True,
        )
    )
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(node_ids):
        deps: tuple[str, ...] = ()
        if idx > 0:
            chosen = data.draw(st.lists(st.sampled_from(node_ids[:idx]), max_size=min(idx, 5), unique=True))
            deps = tuple(chosen)
        specs.append(TaskSpec(task_id=tid, depends_on=deps))
    shuffled = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _verify_lexicographic_plan(shuffled, plan)


def test_lexicographic_tie_break_deterministic() -> None:
    """Ready tasks are always popped in lexicographically smallest order."""
    tasks = (
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b"),
        TaskSpec(task_id="a"),
    )
    plan = compile_execution_plan(tasks, max_steps=100)
    assert plan.ordered_task_ids == ("a", "b", "c")
    assert plan.layer_count == 2
    _verify_lexicographic_plan(tasks, plan)


def test_rejects_cycles_and_budget_overrun() -> None:
    """Reject empty tasks, duplicates, unknown refs, self-loops, cycles, and budget overruns."""
    _expect_plan_error(())
    _expect_plan_error((TaskSpec(task_id="a"), TaskSpec(task_id="a")))
    _expect_plan_error((TaskSpec(task_id="a", depends_on=("missing",)),))
    _expect_plan_error((TaskSpec(task_id="a", depends_on=("a",)),))
    _expect_plan_error((TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("a",))))
    _expect_plan_error(
        (
            TaskSpec(task_id="root"),
            TaskSpec(task_id="x", depends_on=("root", "z")),
            TaskSpec(task_id="y", depends_on=("x",)),
            TaskSpec(task_id="z", depends_on=("y",)),
        )
    )
    chain = tuple(TaskSpec(task_id=f"t{i}", depends_on=(f"t{i - 1}",) if i > 0 else ()) for i in range(6))
    _expect_plan_error(chain, max_steps=1)
    _expect_plan_error(chain, max_steps=2)
    _expect_plan_error((TaskSpec(task_id="a"),), max_steps=0)
    _expect_plan_error((TaskSpec(task_id="a"),), max_steps=1_000_001)
