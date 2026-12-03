"""Falsification tests for topo_planner contracts and lexicographic Kahn planner."""

from hypothesis import given, settings, strategies as st
import icontract
import pytest

from jezz.guards import BudgetExceededError
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_REJECTION_ERRORS: tuple[type[BaseException], ...] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _verify_kahn_order_and_depth(tasks: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-break, and critical-path depth."""
    deps_by_id: dict[str, tuple[str, ...]] = {t.task_id: t.depends_on for t in tasks}
    pos: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    assert len(plan.ordered_task_ids) == len(tasks)
    assert set(pos) == set(deps_by_id)
    scheduled: set[str] = set()
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        ready = [
            cand
            for cand, deps in deps_by_id.items()
            if cand not in scheduled and all(d in scheduled for d in deps)
        ]
        assert tid == min(ready)
        for dep in deps_by_id[tid]:
            assert pos[dep] < pos[tid]
        depths[tid] = 1 + max((depths[d] for d in deps_by_id[tid]), default=0)
        scheduled.add(tid)
    assert plan.layer_count == max(depths.values())


def _expect_rejection(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> None:
    """Assert that compiling invalid or over-budget tasks raises an expected error."""
    with pytest.raises(_REJECTION_ERRORS):
        compile_execution_plan(tasks, max_steps=max_steps)


@settings(max_examples=40, deadline=None)
@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """Verify DAG precedence, lexicographic tie-break, and critical-path depth."""
    task_ids = data.draw(
        st.lists(
            st.text(alphabet="abcdefghij", min_size=1, max_size=6),
            min_size=1,
            max_size=10,
            unique=True,
        ),
    )
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(task_ids):
        prior = task_ids[:idx]
        deps = (
            tuple(data.draw(st.lists(st.sampled_from(prior), max_size=min(4, len(prior)), unique=True)))
            if prior
            else ()
        )
        specs.append(TaskSpec(task_id=tid, depends_on=deps))
    shuffled = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _verify_kahn_order_and_depth(shuffled, plan)


@settings(max_examples=30, deadline=None)
@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """Verify rejection of empty tasks, duplicates, unknown deps, cycles, and budget overruns."""
    _expect_rejection(())
    cycle_ids = data.draw(
        st.lists(
            st.text(alphabet="klmnopqrst", min_size=1, max_size=5),
            min_size=2,
            max_size=6,
            unique=True,
        ),
    )
    cycle_tasks = tuple(
        TaskSpec(task_id=tid, depends_on=(cycle_ids[(idx + 1) % len(cycle_ids)],))
        for idx, tid in enumerate(cycle_ids)
    )
    _expect_rejection(cycle_tasks)
    _expect_rejection((TaskSpec(task_id=cycle_ids[0], depends_on=(cycle_ids[0],)),))
    _expect_rejection((TaskSpec(task_id=cycle_ids[0]), TaskSpec(task_id=cycle_ids[0])))
    _expect_rejection((TaskSpec(task_id=cycle_ids[0], depends_on=("missing_dep_xyz",)),))
    chain_tasks = tuple(
        TaskSpec(task_id=tid, depends_on=(cycle_ids[idx - 1],) if idx > 0 else ())
        for idx, tid in enumerate(cycle_ids)
    )
    _expect_rejection(chain_tasks, max_steps=1)
