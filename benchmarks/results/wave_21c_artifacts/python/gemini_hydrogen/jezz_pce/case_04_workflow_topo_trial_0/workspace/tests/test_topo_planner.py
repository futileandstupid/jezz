"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import heapq

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError, LoopBudget
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXC_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789_-"


def _assert_precedence(tasks: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify every dependency appears strictly before its dependent."""
    positions: dict[str, int] = {
        task_id: idx for idx, task_id in enumerate(plan.ordered_task_ids)
    }
    assert len(positions) == len(tasks)
    for task in tasks:
        for dep_id in task.depends_on:
            assert positions[dep_id] < positions[task.task_id]


def _assert_reference_kahn_and_depth(
    tasks: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    """Verify plan matches lexicographic Kahn order and critical-path depth."""
    deps_map: dict[str, tuple[str, ...]] = {
        task.task_id: tuple(dict.fromkeys(task.depends_on)) for task in tasks
    }
    in_degree: dict[str, int] = {tid: len(deps) for tid, deps in deps_map.items()}
    dependents: dict[str, list[str]] = {tid: [] for tid in deps_map}
    for tid, deps in deps_map.items():
        for dep in deps:
            dependents[dep].append(tid)
    ready: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    expected_order: list[str] = []
    budget = LoopBudget(max_steps=len(tasks) + 1)
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        expected_order.append(current)
        for child in dependents[current]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(ready, child)
    depths: dict[str, int] = {}
    for tid in expected_order:
        depths[tid] = 1 + max((depths[d] for d in deps_map[tid]), default=0)
    assert plan.ordered_task_ids == tuple(expected_order)
    assert plan.layer_count == max(depths.values())


def _expect_rejected(tasks: tuple[TaskSpec, ...], max_steps: int = 10_000) -> None:
    """Assert that compile_execution_plan rejects invalid input or budget overrun."""
    with pytest.raises(_EXC_TYPES):
        compile_execution_plan(tasks, max_steps=max_steps)


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Valid DAGs yield lexicographic Kahn order and critical-path depth."""
    task_ids = data.draw(
        st.lists(
            st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=16),
            min_size=1,
            max_size=20,
            unique=True,
        )
    )
    topo_perm = data.draw(st.permutations(task_ids))
    tasks_list: list[TaskSpec] = []
    for idx, tid in enumerate(topo_perm):
        upstream = topo_perm[:idx]
        chosen_deps = data.draw(
            st.lists(st.sampled_from(upstream), min_size=0, max_size=min(len(upstream), 8), unique=True)
            if upstream
            else st.just([])
        )
        tasks_list.append(TaskSpec(task_id=tid, depends_on=tuple(chosen_deps)))
    shuffled = tuple(data.draw(st.permutations(tasks_list)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _assert_precedence(shuffled, plan)
    _assert_reference_kahn_and_depth(shuffled, plan)


def test_lexicographic_tie_break_and_single_layer() -> None:
    """Deterministic checks for lexicographic tie-breaking and single-layer depth."""
    single = (TaskSpec(task_id="solo"),)
    single_plan = compile_execution_plan(single)
    assert single_plan.ordered_task_ids == ("solo",)
    assert single_plan.layer_count == 1
    tie_tasks = (
        TaskSpec(task_id="c"),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="a"),
    )
    tie_plan = compile_execution_plan(tie_tasks)
    assert tie_plan.ordered_task_ids == ("a", "b", "c")
    assert tie_plan.layer_count == 2


@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """INV-002: Rejects empty, duplicates, unknown refs, cycles, and budget overruns."""
    _expect_rejected(())
    task_ids = data.draw(
        st.lists(
            st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=12),
            min_size=2,
            max_size=10,
            unique=True,
        )
    )
    dup_id = task_ids[0]
    _expect_rejected((TaskSpec(task_id=dup_id), TaskSpec(task_id=dup_id)))
    unknown_id = f"{dup_id}_missing"
    _expect_rejected((TaskSpec(task_id=dup_id, depends_on=(unknown_id,)),))
    _expect_rejected((TaskSpec(task_id=dup_id, depends_on=(dup_id,)),))
    cycle_len = len(task_ids)
    cycle_tasks = tuple(
        TaskSpec(task_id=task_ids[i], depends_on=(task_ids[(i + 1) % cycle_len],))
        for i in range(cycle_len)
    )
    _expect_rejected(cycle_tasks)
    chain_tasks = tuple(
        TaskSpec(task_id=tid, depends_on=(task_ids[i - 1],) if i > 0 else ())
        for i, tid in enumerate(task_ids)
    )
    _expect_rejected(chain_tasks, max_steps=1)
