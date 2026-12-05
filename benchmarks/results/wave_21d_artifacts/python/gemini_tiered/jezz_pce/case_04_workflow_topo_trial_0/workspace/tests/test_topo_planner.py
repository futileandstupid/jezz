"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import icontract
import pytest
from hypothesis import given, strategies as st

from jezz.guards import BudgetExceededError
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_TASK_ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789_-"


def _assert_lexicographic_order(specs: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-breaking, and layer_count."""
    deps_by_id: dict[str, frozenset[str]] = {s.task_id: frozenset(s.depends_on) for s in specs}
    pos: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    assert len(plan.ordered_task_ids) == len(specs)
    assert set(plan.ordered_task_ids) == set(deps_by_id)
    for tid, deps in deps_by_id.items():
        for dep in deps:
            assert pos[dep] < pos[tid]
    scheduled: set[str] = set()
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        ready = [
            cand for cand, cand_deps in deps_by_id.items()
            if cand not in scheduled and cand_deps <= scheduled
        ]
        assert tid == min(ready)
        scheduled.add(tid)
        depths[tid] = 1 + max((depths[d] for d in deps_by_id[tid]), default=0)
    assert plan.layer_count == max(depths.values())


def _expect_plan_rejected(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> None:
    """Assert that compile_execution_plan rejects invalid inputs or budget overruns."""
    with pytest.raises((ValueError, TypeError, icontract.ViolationError, BudgetExceededError)):
        compile_execution_plan(tasks, max_steps=max_steps)


@given(data=st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every dependency precedes its dependent using lexicographic tie-break."""
    task_ids = data.draw(
        st.lists(st.text(alphabet=_TASK_ID_ALPHABET, min_size=1, max_size=16), min_size=1, max_size=12, unique=True)
    )
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(task_ids):
        prior = task_ids[:idx]
        deps = data.draw(st.lists(st.sampled_from(prior), max_size=len(prior), unique=True)) if prior else []
        specs.append(TaskSpec(task_id=tid, depends_on=tuple(deps)))
    shuffled = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled)
    _assert_lexicographic_order(shuffled, plan)


@given(data=st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """INV-002: Rejects empty tasks, duplicates, unknown refs, cycles, and budget overruns."""
    task_ids = data.draw(
        st.lists(st.text(alphabet=_TASK_ID_ALPHABET, min_size=1, max_size=16), min_size=3, max_size=10, unique=True)
    )
    _expect_plan_rejected(())
    _expect_plan_rejected((TaskSpec(task_id=task_ids[0]), TaskSpec(task_id=task_ids[0])))
    _expect_plan_rejected((TaskSpec(task_id=task_ids[0], depends_on=(f"{task_ids[0]}_missing",)),))
    _expect_plan_rejected((TaskSpec(task_id=task_ids[0], depends_on=(task_ids[0],)),))
    cycle_specs = tuple(
        TaskSpec(task_id=tid, depends_on=(task_ids[(i + 1) % len(task_ids)],))
        for i, tid in enumerate(task_ids)
    )
    _expect_plan_rejected(cycle_specs)
    chain_specs = tuple(
        TaskSpec(task_id=tid, depends_on=(task_ids[i - 1],) if i > 0 else ())
        for i, tid in enumerate(task_ids)
    )
    _expect_plan_rejected(chain_specs, max_steps=1)
    _expect_plan_rejected((TaskSpec(task_id=task_ids[0]),), max_steps=0)
