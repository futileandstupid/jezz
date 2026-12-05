"""Falsification test suite for step-bounded lexicographic Kahn topological planner."""

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXC_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789_-"


def _verify_lexicographic_kahn_plan(
    specs: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    """Verify topological precedence, lexicographic tie-break, and layer_count."""
    assert len(plan.ordered_task_ids) == len(specs)
    dep_map = {spec.task_id: spec.depends_on for spec in specs}
    assert set(plan.ordered_task_ids) == set(dep_map)

    pos = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    for spec in specs:
        for dep in spec.depends_on:
            assert pos[dep] < pos[spec.task_id]

    seen: set[str] = set()
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        ready = [
            spec.task_id
            for spec in specs
            if spec.task_id not in seen and all(d in seen for d in spec.depends_on)
        ]
        assert ready
        assert tid == min(ready)
        seen.add(tid)
        depths[tid] = 1 + max((depths[d] for d in dep_map[tid]), default=0)

    assert plan.layer_count == max(depths.values())


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Every valid DAG yields lexicographic Kahn order and exact depth."""
    node_ids = data.draw(
        st.lists(
            st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=12),
            min_size=1,
            max_size=12,
            unique=True,
        )
    )
    specs: list[TaskSpec] = []
    for idx, tid in enumerate(node_ids):
        dep_indices = data.draw(
            st.lists(
                st.integers(min_value=0, max_value=idx - 1),
                min_size=0,
                max_size=min(idx, 4),
                unique=True,
            )
            if idx > 0
            else st.just([])
        )
        deps = tuple(node_ids[d_idx] for d_idx in dep_indices)
        specs.append(TaskSpec(task_id=tid, depends_on=deps))

    shuffled = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    _verify_lexicographic_kahn_plan(shuffled, plan)


def test_lexicographic_tie_break_and_diamond_depth() -> None:
    """Verify deterministic lexicographic tie-breaking and critical-path depth."""
    specs = (
        TaskSpec(task_id="z_leaf", depends_on=("m_mid", "a_mid")),
        TaskSpec(task_id="m_mid", depends_on=("root",)),
        TaskSpec(task_id="a_mid", depends_on=("root",)),
        TaskSpec(task_id="root", depends_on=()),
        TaskSpec(task_id="b_indep", depends_on=()),
    )
    plan = compile_execution_plan(specs, max_steps=1_000)
    _verify_lexicographic_kahn_plan(specs, plan)
    assert plan.ordered_task_ids == ("b_indep", "root", "a_mid", "m_mid", "z_leaf")
    assert plan.layer_count == 3


@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """INV-002: Reject cycles, unknown refs, duplicates, empty tasks, and budget overrun."""
    cycle_ids = data.draw(
        st.lists(
            st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=10),
            min_size=2,
            max_size=8,
            unique=True,
        )
    )
    cycle_specs = tuple(
        TaskSpec(
            task_id=cycle_ids[idx],
            depends_on=(cycle_ids[(idx + 1) % len(cycle_ids)],),
        )
        for idx in range(len(cycle_ids))
    )
    with pytest.raises(_EXC_TYPES):
        compile_execution_plan(cycle_specs, max_steps=10_000)

    chain_specs = tuple(
        TaskSpec(
            task_id=cycle_ids[idx],
            depends_on=(cycle_ids[idx - 1],) if idx > 0 else (),
        )
        for idx in range(len(cycle_ids))
    )
    with pytest.raises(_EXC_TYPES):
        compile_execution_plan(chain_specs, max_steps=1)


def test_rejects_empty_duplicates_unknown_and_self_loop() -> None:
    """Verify rejection of empty tasks, duplicate IDs, unknown deps, and self-loops."""
    with pytest.raises(_EXC_TYPES):
        compile_execution_plan((), max_steps=100)

    with pytest.raises(_EXC_TYPES):
        compile_execution_plan(
            (TaskSpec(task_id="dup", depends_on=()), TaskSpec(task_id="dup", depends_on=())),
            max_steps=100,
        )

    with pytest.raises(_EXC_TYPES):
        compile_execution_plan(
            (TaskSpec(task_id="a", depends_on=("missing",)),),
            max_steps=100,
        )

    with pytest.raises(_EXC_TYPES):
        compile_execution_plan(
            (TaskSpec(task_id="self", depends_on=("self",)),),
            max_steps=100,
        )

    with pytest.raises(_EXC_TYPES):
        compile_execution_plan(
            (TaskSpec(task_id="ok", depends_on=()),),
            max_steps=0,
        )
