"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from topo_planner.contracts import TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS: tuple[type[Exception], ...] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _verify_plan_invariants(
    tasks: tuple[TaskSpec, ...],
    ordered_task_ids: tuple[str, ...],
    layer_count: int,
) -> None:
    """Assert permutation, dependency precedence, lexicographic tie-break, and layer_count."""
    task_map = {task.task_id: task.depends_on for task in tasks}
    assert len(ordered_task_ids) == len(tasks)
    assert set(ordered_task_ids) == set(task_map)

    pos = {tid: idx for idx, tid in enumerate(ordered_task_ids)}
    depths: dict[str, int] = {}
    emitted: set[str] = set()
    for tid in ordered_task_ids:
        deps = task_map[tid]
        for dep in deps:
            assert pos[dep] < pos[tid]
        ready = [
            candidate
            for candidate, c_deps in task_map.items()
            if candidate not in emitted and all(d in emitted for d in c_deps)
        ]
        assert tid == min(ready)
        emitted.add(tid)
        depths[tid] = 1 + max((depths[d] for d in deps), default=0)

    assert layer_count == max(depths.values())


def _expect_compile_error(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> None:
    """Assert that compile_execution_plan raises a contract or budget error."""
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(tasks, max_steps=max_steps)


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """Verify Kahn lexicographic order, dependency precedence, and critical-path depth."""
    count = data.draw(st.integers(min_value=1, max_value=16))
    raw_ids = data.draw(
        st.lists(
            st.text(
                alphabet=st.characters(min_codepoint=97, max_codepoint=122),
                min_size=1,
                max_size=8,
            ),
            min_size=count,
            max_size=count,
            unique=True,
        )
    )
    topo_perm = data.draw(st.permutations(raw_ids))
    specs: list[TaskSpec] = []
    for idx, task_id in enumerate(topo_perm):
        prior = topo_perm[:idx]
        deps = (
            tuple(data.draw(st.lists(st.sampled_from(prior), unique=True, max_size=len(prior))))
            if prior
            else ()
        )
        specs.append(TaskSpec(task_id=task_id, depends_on=deps))
    shuffled_specs = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled_specs, max_steps=10_000)
    _verify_plan_invariants(shuffled_specs, plan.ordered_task_ids, plan.layer_count)


@given(st.data())
def test_rejects_cycles_and_budget_overrun(data: st.DataObject) -> None:
    """Verify cycles, unknown refs, duplicates, empty tasks, and budget overruns fail."""
    _expect_compile_error(())

    tid_a = data.draw(st.text(alphabet="abcdefgh", min_size=1, max_size=6))
    tid_b = f"{tid_a}_b"
    tid_unknown = f"{tid_a}_missing"

    _expect_compile_error((TaskSpec(task_id=tid_a), TaskSpec(task_id=tid_a)))
    _expect_compile_error((TaskSpec(task_id=tid_a, depends_on=(tid_unknown,)),))
    _expect_compile_error((TaskSpec(task_id=tid_a, depends_on=(tid_a,)),))

    cycle_len = data.draw(st.integers(min_value=2, max_value=6))
    cycle_ids = [f"{tid_a}_{i}" for i in range(cycle_len)]
    cycle_tasks = tuple(
        TaskSpec(task_id=cycle_ids[i], depends_on=(cycle_ids[(i + 1) % cycle_len],))
        for i in range(cycle_len)
    )
    _expect_compile_error(cycle_tasks)

    chain_len = data.draw(st.integers(min_value=3, max_value=8))
    chain_tasks = tuple(
        TaskSpec(
            task_id=f"{tid_b}_{i}",
            depends_on=((f"{tid_b}_{i - 1}",) if i > 0 else ()),
        )
        for i in range(chain_len)
    )
    _expect_compile_error(chain_tasks, max_steps=1)


def test_independent_tasks_layer_count_is_one() -> None:
    """Verify independent tasks emit in lexicographic order with layer_count == 1."""
    tasks = (
        TaskSpec(task_id="charlie"),
        TaskSpec(task_id="alpha"),
        TaskSpec(task_id="bravo"),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("alpha", "bravo", "charlie")
    assert plan.layer_count == 1


def test_diamond_dag_lexicographic_tie_break_and_depth() -> None:
    """Verify diamond DAG selects lexicographically smallest ready task and computes depth."""
    tasks = (
        TaskSpec(task_id="d", depends_on=("c", "b")),
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="a"),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a", "b", "c", "d")
    assert plan.layer_count == 3


def test_invalid_max_steps_rejected() -> None:
    """Verify out-of-range max_steps values are rejected."""
    tasks = (TaskSpec(task_id="a"),)
    _expect_compile_error(tasks, max_steps=0)
    _expect_compile_error(tasks, max_steps=1_000_001)
