"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import heapq

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from jezz.guards import BudgetExceededError
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_TASK_ID_ST = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-",
    min_size=1,
    max_size=16,
)


def _assert_kahn_order_and_depth(
    specs: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    """Verify precedence, lexicographic Kahn tie-break, and critical-path depth."""
    spec_map: dict[str, TaskSpec] = {spec.task_id: spec for spec in specs}
    assert len(plan.ordered_task_ids) == len(specs)
    assert set(plan.ordered_task_ids) == set(spec_map)

    positions: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    dependents: dict[str, list[str]] = {tid: [] for tid in spec_map}
    in_degree: dict[str, int] = {}
    for spec in specs:
        unique_deps = set(spec.depends_on)
        in_degree[spec.task_id] = len(unique_deps)
        for dep in unique_deps:
            assert positions[dep] < positions[spec.task_id]
            dependents[dep].append(spec.task_id)

    ready: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    expected_order: list[str] = []
    for _ in range(len(specs)):
        current = heapq.heappop(ready)
        expected_order.append(current)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready, nxt)

    assert plan.ordered_task_ids == tuple(expected_order)
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        deps = spec_map[tid].depends_on
        depths[tid] = 1 if not deps else 1 + max(depths[d] for d in deps)
    assert plan.layer_count == max(depths.values())


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every valid DAG produces lexicographic Kahn order and exact depth."""
    node_count = data.draw(st.integers(min_value=1, max_value=14))
    task_ids = data.draw(
        st.lists(_TASK_ID_ST, min_size=node_count, max_size=node_count, unique=True)
    )
    topo_perm = data.draw(st.permutations(list(range(node_count))))
    raw_specs: list[TaskSpec] = []
    for idx, node_idx in enumerate(topo_perm):
        preceding = [task_ids[topo_perm[j]] for j in range(idx)]
        deps = (
            tuple(data.draw(st.sets(st.sampled_from(preceding), max_size=min(idx, 6))))
            if preceding
            else ()
        )
        raw_specs.append(TaskSpec(task_id=task_ids[node_idx], depends_on=deps))

    shuffled = tuple(data.draw(st.permutations(raw_specs)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _assert_kahn_order_and_depth(shuffled, plan)


@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """INV-002: Cycles, unknown refs, duplicates, empty tasks, and overruns fail."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(())

    cycle_len = data.draw(st.integers(min_value=2, max_value=6))
    ids = data.draw(
        st.lists(_TASK_ID_ST, min_size=cycle_len + 1, max_size=cycle_len + 1, unique=True)
    )
    dup_specs = (TaskSpec(task_id=ids[0]), TaskSpec(task_id=ids[0]))
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(dup_specs)

    unknown_specs = (TaskSpec(task_id=ids[0], depends_on=(ids[1],)),)
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(unknown_specs)

    self_loop_specs = (TaskSpec(task_id=ids[0], depends_on=(ids[0],)),)
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(self_loop_specs)

    cycle_specs = tuple(
        TaskSpec(task_id=ids[i], depends_on=(ids[(i + 1) % cycle_len],))
        for i in range(cycle_len)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(cycle_specs)

    chain_specs = tuple(
        TaskSpec(task_id=ids[i], depends_on=(ids[i - 1],) if i > 0 else ())
        for i in range(cycle_len + 1)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain_specs, max_steps=1)

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id=ids[0]),), max_steps=0)


def test_concrete_tiebreak_and_layer_count() -> None:
    """Verify lexicographic tie-break and layer_count on a known branching DAG."""
    specs = (
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b", depends_on=()),
        TaskSpec(task_id="a", depends_on=()),
        TaskSpec(task_id="d", depends_on=("b", "c")),
    )
    plan = compile_execution_plan(specs, max_steps=100)
    assert plan.ordered_task_ids == ("a", "b", "c", "d")
    assert plan.layer_count == 3
