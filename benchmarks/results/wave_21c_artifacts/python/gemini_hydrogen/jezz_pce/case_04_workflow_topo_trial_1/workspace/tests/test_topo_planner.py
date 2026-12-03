"""Falsification tests for the step-bounded lexicographic topological planner."""

from typing import Final

import icontract
import pytest
from hypothesis import given, strategies as st

from jezz.guards import BudgetExceededError
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_ALLOWED_ERRORS: Final = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _verify_lexicographic_kahn_plan(specs: tuple[TaskSpec, ...], plan: ExecutionPlan) -> None:
    """Verify topological precedence, lexicographic tie-breaking, and critical-path depth."""
    deps_by_id: dict[str, tuple[str, ...]] = {s.task_id: s.depends_on for s in specs}
    pos: dict[str, int] = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    assert len(plan.ordered_task_ids) == len(specs)
    assert set(plan.ordered_task_ids) == set(deps_by_id)
    scheduled: set[str] = set()
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        ready = [
            cand
            for cand, deps in deps_by_id.items()
            if cand not in scheduled and all(d in scheduled for d in deps)
        ]
        assert ready
        assert tid == min(ready)
        for dep in deps_by_id[tid]:
            assert pos[dep] < pos[tid]
        depths[tid] = 1 if not deps_by_id[tid] else 1 + max(depths[d] for d in deps_by_id[tid])
        scheduled.add(tid)
    assert plan.layer_count == max(depths.values())


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """Every valid DAG within max_steps yields the lexicographic Kahn order and critical-path depth."""
    count = data.draw(st.integers(min_value=1, max_value=12))
    ids = data.draw(
        st.lists(
            st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=8),
            min_size=count,
            max_size=count,
            unique=True,
        )
    )
    perm = data.draw(st.permutations(ids))
    specs_list: list[TaskSpec] = []
    for idx, tid in enumerate(perm):
        preds = perm[:idx]
        deps = data.draw(st.lists(st.sampled_from(preds), max_size=min(idx, 4), unique=True)) if preds else []
        specs_list.append(TaskSpec(task_id=tid, depends_on=tuple(deps)))
    shuffled = tuple(data.draw(st.permutations(specs_list)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _verify_lexicographic_kahn_plan(shuffled, plan)


def test_rejects_cycles_and_budget_overrun() -> None:
    """Empty inputs, duplicate IDs, unknown deps, cycles, and budget overruns raise errors."""
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan(())
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a"), TaskSpec(task_id="a")))
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("missing",)),))
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("a",)),))
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan(
            (
                TaskSpec(task_id="a", depends_on=("b",)),
                TaskSpec(task_id="b", depends_on=("a",)),
            )
        )
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan(
            (
                TaskSpec(task_id="root"),
                TaskSpec(task_id="a", depends_on=("root", "c")),
                TaskSpec(task_id="b", depends_on=("a",)),
                TaskSpec(task_id="c", depends_on=("b",)),
            )
        )
    chain = tuple(
        TaskSpec(task_id=f"n{i}", depends_on=(f"n{i - 1}",) if i > 0 else ())
        for i in range(6)
    )
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan(chain, max_steps=1)
    with pytest.raises(_ALLOWED_ERRORS):
        compile_execution_plan((TaskSpec(task_id="a"),), max_steps=0)
