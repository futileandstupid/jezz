"""Falsification tests for the step-bounded lexicographic Kahn topological planner."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan


def _expect_plan_error(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> None:
    """Assert that compiling ``tasks`` with ``max_steps`` raises a contract or budget error."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        compile_execution_plan(tasks, max_steps=max_steps)


def _build_dag_tasks(data: st.DataObject) -> tuple[TaskSpec, ...]:
    """Draw a random acyclic task graph with permuted input order."""
    node_count = data.draw(st.integers(min_value=1, max_value=12))
    id_gen = st.text(
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
        min_size=1,
        max_size=8,
    )
    ordered_ids = data.draw(st.lists(id_gen, min_size=node_count, max_size=node_count, unique=True))
    specs: list[TaskSpec] = []
    for idx, task_id in enumerate(ordered_ids):
        dep_indices = (
            data.draw(st.lists(st.integers(min_value=0, max_value=idx - 1), unique=True))
            if idx > 0
            else []
        )
        deps = tuple(ordered_ids[d] for d in dep_indices)
        specs.append(TaskSpec(task_id=task_id, depends_on=deps))
    perm = data.draw(st.permutations(range(node_count)))
    return tuple(specs[i] for i in perm)


def _verify_lexicographic_kahn_plan(tasks: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-breaking, and critical-path depth."""
    deps_by_id: dict[str, tuple[str, ...]] = {t.task_id: t.depends_on for t in tasks}
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(plan.ordered_task_ids) == set(deps_by_id)
    pos: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for task_id, deps in deps_by_id.items():
        for dep in deps:
            assert pos[dep] < pos[task_id]
    completed: set[str] = set()
    remaining: set[str] = set(deps_by_id)
    depth: dict[str, int] = {}
    for chosen in plan.ordered_task_ids:
        ready = [tid for tid in remaining if all(d in completed for d in deps_by_id[tid])]
        assert chosen == min(ready)
        completed.add(chosen)
        remaining.remove(chosen)
        depth[chosen] = 1 + max((depth[d] for d in deps_by_id[chosen]), default=0)
    assert plan.layer_count == max(depth.values())


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every valid DAG produces the lexicographically smallest topological order and depth."""
    tasks = _build_dag_tasks(data)
    plan = compile_execution_plan(tasks, max_steps=10_000)
    assert isinstance(plan, ExecutionPlan)
    _verify_lexicographic_kahn_plan(tasks, plan)


@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """INV-002: Empty tasks, duplicates, unknown deps, cycles, and budget overruns raise errors."""
    _expect_plan_error(())
    id_gen = st.text(
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
        min_size=1,
        max_size=8,
    )
    pair = data.draw(st.lists(id_gen, min_size=2, max_size=2, unique=True))
    _expect_plan_error((TaskSpec(task_id=pair[0]), TaskSpec(task_id=pair[0])))
    _expect_plan_error((TaskSpec(task_id=pair[0], depends_on=(pair[1],)),))
    _expect_plan_error((TaskSpec(task_id=pair[0], depends_on=(pair[0],)),))
    cycle_ids = data.draw(st.lists(id_gen, min_size=2, max_size=6, unique=True))
    cycle_tasks = tuple(
        TaskSpec(task_id=cycle_ids[i], depends_on=(cycle_ids[(i + 1) % len(cycle_ids)],))
        for i in range(len(cycle_ids))
    )
    _expect_plan_error(cycle_tasks)
    chain_ids = data.draw(st.lists(id_gen, min_size=4, max_size=10, unique=True))
    chain_tasks = tuple(
        TaskSpec(task_id=chain_ids[i], depends_on=(chain_ids[i - 1],) if i > 0 else ())
        for i in range(len(chain_ids))
    )
    _expect_plan_error(chain_tasks, max_steps=1)
    _expect_plan_error((TaskSpec(task_id=pair[0]),), max_steps=0)
