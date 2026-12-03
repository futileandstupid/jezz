"""Falsification tests for step-bounded lexicographic Kahn topological planner."""

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _verify_lexicographic_kahn_and_depth(
    tasks: tuple[TaskSpec, ...],
    plan: ExecutionPlan,
) -> None:
    assert len(plan.ordered_task_ids) == len(tasks)
    task_ids = {task.task_id for task in tasks}
    assert set(plan.ordered_task_ids) == task_ids

    pos = {tid: idx for idx, tid in enumerate(plan.ordered_task_ids)}
    deps_map = {task.task_id: set(task.depends_on) for task in tasks}
    for task in tasks:
        for dep in task.depends_on:
            assert pos[dep] < pos[task.task_id]

    remaining = {tid: set(deps) for tid, deps in deps_map.items()}
    depths: dict[str, int] = {}
    for tid in plan.ordered_task_ids:
        ready = [node_id for node_id, deps in remaining.items() if not deps]
        assert tid == min(ready)
        del remaining[tid]
        for deps in remaining.values():
            deps.discard(tid)
        node_deps = deps_map[tid]
        depths[tid] = 1 if not node_deps else 1 + max(depths[d] for d in node_deps)

    assert plan.layer_count == max(depths.values())


def _expect_plan_error(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        compile_execution_plan(tasks, max_steps=max_steps)


@given(st.data())
def test_lexicographic_topological_precedence(data: st.DataObject) -> None:
    """INV-001: Valid DAGs produce lexicographic Kahn order and exact critical-path depth."""
    node_count = data.draw(st.integers(min_value=1, max_value=15))
    id_strategy = st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-",
        min_size=1,
        max_size=12,
    )
    raw_ids = data.draw(
        st.lists(id_strategy, min_size=node_count, max_size=node_count, unique=True),
    )
    specs: list[TaskSpec] = []
    for idx, task_id in enumerate(raw_ids):
        if idx == 0:
            specs.append(TaskSpec(task_id=task_id))
            continue
        deps = data.draw(
            st.lists(st.sampled_from(raw_ids[:idx]), min_size=0, max_size=min(idx, 5), unique=True),
        )
        specs.append(TaskSpec(task_id=task_id, depends_on=tuple(deps)))

    shuffled = tuple(data.draw(st.permutations(specs)))
    plan = compile_execution_plan(shuffled, max_steps=10_000)
    assert isinstance(plan, ExecutionPlan)
    _verify_lexicographic_kahn_and_depth(shuffled, plan)


def test_deterministic_dag_depths() -> None:
    """Verify deterministic tie-breaking and critical-path layer_count on edge cases."""
    single = compile_execution_plan((TaskSpec(task_id="only"),))
    assert single.ordered_task_ids == ("only",)
    assert single.layer_count == 1

    independent = compile_execution_plan(
        (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b")),
    )
    assert independent.ordered_task_ids == ("a", "b", "c")
    assert independent.layer_count == 1

    branched = compile_execution_plan(
        (
            TaskSpec(task_id="b", depends_on=("c",)),
            TaskSpec(task_id="a"),
            TaskSpec(task_id="c"),
        ),
    )
    assert branched.ordered_task_ids == ("a", "c", "b")
    assert branched.layer_count == 2


def test_rejects_cycles_and_budget_overrun() -> None:
    """INV-002: Reject empty tasks, duplicates, unknown deps, self-loops, cycles, and budget overruns."""
    _expect_plan_error(())
    _expect_plan_error((TaskSpec(task_id="a"), TaskSpec(task_id="a")))
    _expect_plan_error((TaskSpec(task_id="a", depends_on=("missing",)),))
    _expect_plan_error((TaskSpec(task_id="a", depends_on=("a",)),))
    _expect_plan_error(
        (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
        ),
    )
    _expect_plan_error(
        (
            TaskSpec(task_id="root"),
            TaskSpec(task_id="x", depends_on=("z", "root")),
            TaskSpec(task_id="y", depends_on=("x",)),
            TaskSpec(task_id="z", depends_on=("y",)),
        ),
    )
    chain = (
        TaskSpec(task_id="t1"),
        TaskSpec(task_id="t2", depends_on=("t1",)),
        TaskSpec(task_id="t3", depends_on=("t2",)),
        TaskSpec(task_id="t4", depends_on=("t3",)),
    )
    _expect_plan_error(chain, max_steps=1)
    _expect_plan_error(chain, max_steps=0)


@given(st.data())
def test_property_rejects_cycles_and_tight_budgets(data: st.DataObject) -> None:
    """Property check: random cycles and graphs exceeding max_steps always raise."""
    cycle_len = data.draw(st.integers(min_value=2, max_value=10))
    cycle_ids = [f"n_{i}" for i in range(cycle_len)]
    cycle_tasks = tuple(
        TaskSpec(task_id=cycle_ids[i], depends_on=(cycle_ids[(i - 1) % cycle_len],))
        for i in range(cycle_len)
    )
    _expect_plan_error(cycle_tasks)

    chain_len = data.draw(st.integers(min_value=3, max_value=12))
    chain_tasks = tuple(
        TaskSpec(task_id=f"c_{i}", depends_on=() if i == 0 else (f"c_{i - 1}",))
        for i in range(chain_len)
    )
    _expect_plan_error(chain_tasks, max_steps=1)
