"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

from __future__ import annotations

import heapq

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_TASK_ID_ST = st.text(
    alphabet=st.characters(min_codepoint=97, max_codepoint=122),
    min_size=1,
    max_size=8,
)


def _verify_kahn_plan(specs: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-breaking, and critical-path depth."""
    by_id: dict[str, TaskSpec] = {spec.task_id: spec for spec in specs}
    dependents: dict[str, list[str]] = {spec.task_id: [] for spec in specs}
    indegree: dict[str, int] = {}
    for spec in specs:
        unique_deps = set(spec.depends_on)
        indegree[spec.task_id] = len(unique_deps)
        for dep in unique_deps:
            dependents[dep].append(spec.task_id)
    ready: list[str] = [tid for tid, deg in indegree.items() if deg == 0]
    heapq.heapify(ready)
    expected_order: list[str] = []
    for _ in range(len(specs)):
        current = heapq.heappop(ready)
        expected_order.append(current)
        for nxt in dependents[current]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(ready, nxt)
    assert plan.ordered_task_ids == tuple(expected_order)
    pos: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    depth: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        deps = by_id[tid].depends_on
        for dep in deps:
            assert pos[dep] < pos[tid]
        depth[tid] = 1 if not deps else 1 + max(depth[dep] for dep in deps)
    assert plan.layer_count == max(depth.values())


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every valid DAG yields lexicographic Kahn order and exact layer_count."""
    ids_set = data.draw(st.sets(_TASK_ID_ST, min_size=1, max_size=10))
    perm = data.draw(st.permutations(sorted(ids_set)))
    specs_list: list[TaskSpec] = []
    for idx, tid in enumerate(perm):
        prior = perm[:idx]
        deps: tuple[str, ...] = ()
        if prior:
            chosen = data.draw(st.sets(st.sampled_from(prior), min_size=0, max_size=min(idx, 4)))
            deps = tuple(sorted(chosen))
        specs_list.append(TaskSpec(task_id=tid, depends_on=deps))
    shuffled = tuple(data.draw(st.permutations(specs_list)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _verify_kahn_plan(shuffled, plan)


def _assert_rejects(specs: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> None:
    """Assert that compile_execution_plan rejects invalid inputs or budget overruns."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(specs, max_steps=max_steps)


@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """INV-002: Reject empty tasks, duplicates, unknown deps, self-loops, cycles, and overruns."""
    _assert_rejects(())
    ids = sorted(data.draw(st.sets(_TASK_ID_ST, min_size=3, max_size=7)))
    _assert_rejects((TaskSpec(task_id=ids[0]), TaskSpec(task_id=ids[0], depends_on=())))
    _assert_rejects((TaskSpec(task_id=ids[0], depends_on=(f"{ids[0]}_missing",)),))
    _assert_rejects((TaskSpec(task_id=ids[0], depends_on=(ids[0],)),))
    cycle_len = data.draw(st.integers(min_value=2, max_value=len(ids)))
    cycle_ids = ids[:cycle_len]
    cycle_specs = tuple(
        TaskSpec(task_id=cycle_ids[i], depends_on=(cycle_ids[(i + 1) % cycle_len],))
        for i in range(cycle_len)
    )
    _assert_rejects(cycle_specs)
    chain_specs = tuple(
        TaskSpec(task_id=ids[i], depends_on=() if i == 0 else (ids[i - 1],))
        for i in range(len(ids))
    )
    _assert_rejects(chain_specs, max_steps=1)
