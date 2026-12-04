"""Falsification and invariant tests for topo_planner."""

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
    max_size=12,
)


def _verify_lexicographic_kahn_plan(
    tasks: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    """Verify precedence, lexicographic tie-breaking, and critical-path depth."""
    assert isinstance(plan, ExecutionPlan)
    deps_by_id: dict[str, tuple[str, ...]] = {t.task_id: t.depends_on for t in tasks}
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(plan.ordered_task_ids) == set(deps_by_id)

    pos = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for spec in tasks:
        for dep_id in spec.depends_on:
            assert pos[dep_id] < pos[spec.task_id]

    completed: set[str] = set()
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        ready = [
            cand_id
            for cand_id, cand_deps in deps_by_id.items()
            if cand_id not in completed and all(d in completed for d in cand_deps)
        ]
        assert tid == min(ready)
        completed.add(tid)
        node_deps = deps_by_id[tid]
        depths[tid] = 1 if not node_deps else 1 + max(depths[d] for d in node_deps)

    assert plan.layer_count == max(depths.values())


def _draw_dag(data: st.DataObject, min_nodes: int = 1, max_nodes: int = 14) -> tuple[TaskSpec, ...]:
    """Draw a random valid DAG with shuffled task order."""
    task_ids = data.draw(st.lists(_TASK_ID_ST, min_size=min_nodes, max_size=max_nodes, unique=True))
    topo_perm = data.draw(st.permutations(task_ids))
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(topo_perm):
        if idx == 0:
            specs.append(TaskSpec(task_id=tid, depends_on=()))
            continue
        dep_indices = data.draw(
            st.lists(
                st.integers(min_value=0, max_value=idx - 1),
                min_size=0,
                max_size=min(idx, 5),
                unique=True,
            )
        )
        deps = tuple(topo_perm[j] for j in dep_indices)
        specs.append(TaskSpec(task_id=tid, depends_on=deps))
    shuffled = data.draw(st.permutations(specs))
    return tuple(shuffled)


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every dependency precedes its dependent using lexicographic Kahn tie-break."""
    tasks = _draw_dag(data, min_nodes=1, max_nodes=14)
    plan = compile_execution_plan(tasks, max_steps=10_000)
    _verify_lexicographic_kahn_plan(tasks, plan)


def test_deterministic_dag_edge_cases() -> None:
    """Verify single-node, disconnected tie-break, and diamond critical-path depth."""
    single = (TaskSpec(task_id="solo"),)
    single_plan = compile_execution_plan(single)
    _verify_lexicographic_kahn_plan(single, single_plan)
    assert single_plan.layer_count == 1

    diamond = (
        TaskSpec(task_id="d", depends_on=("b", "c")),
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="0_free"),
    )
    diamond_plan = compile_execution_plan(diamond)
    _verify_lexicographic_kahn_plan(diamond, diamond_plan)
    assert diamond_plan.ordered_task_ids == ("0_free", "a", "b", "c", "d")
    assert diamond_plan.layer_count == 3


def test_rejects_cycles_and_budget_overrun() -> None:
    """INV-002: Reject empty tasks, duplicates, unknown refs, cycles, and budget overruns."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(())

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="dup"), TaskSpec(task_id="dup")))

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("ghost",)),))

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="self", depends_on=("self",)),))

    cycle_tasks = (
        TaskSpec(task_id="a", depends_on=("c",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("b",)),
        TaskSpec(task_id="free"),
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(cycle_tasks)

    chain = (
        TaskSpec(task_id="t1"),
        TaskSpec(task_id="t2", depends_on=("t1",)),
        TaskSpec(task_id="t3", depends_on=("t2",)),
        TaskSpec(task_id="t4", depends_on=("t3",)),
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(chain, max_steps=1)

    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="x"),), max_steps=0)


@given(st.data())
def test_cycle_and_budget_falsification(data: st.DataObject) -> None:
    """INV-002: Random cycles and insufficient max_steps always raise."""
    task_ids = data.draw(st.lists(_TASK_ID_ST, min_size=2, max_size=10, unique=True))
    n = len(task_ids)
    cycle_specs = tuple(
        TaskSpec(task_id=task_ids[i], depends_on=(task_ids[(i + 1) % n],))
        for i in range(n)
    )
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(cycle_specs)

    dag = _draw_dag(data, min_nodes=4, max_nodes=12)
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(dag, max_steps=1)
