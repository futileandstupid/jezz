"""Unit tests for topo_planner."""

import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


def test_independent_tasks_lexicographical_order() -> None:
    tasks = (
        TaskSpec(task_id="c"),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)


def test_diamond_dag_order_and_depth() -> None:
    tasks = (
        TaskSpec(task_id="d", depends_on=("b", "c")),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="a"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("a", "b", "c", "d"),
        layer_count=3,
    )


def test_multi_frontier_lexicographical_tie_breaking() -> None:
    tasks = (
        TaskSpec(task_id="b", depends_on=("z",)),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="z"),
        TaskSpec(task_id="m", depends_on=("a",)),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("a", "m", "z", "b"),
        layer_count=2,
    )


def test_duplicate_prerequisites_deduplicated() -> None:
    tasks = (
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b", depends_on=("a", "a")),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


def test_disconnected_components_differing_depths() -> None:
    tasks = (
        TaskSpec(task_id="x1"),
        TaskSpec(task_id="x2", depends_on=("x1",)),
        TaskSpec(task_id="x3", depends_on=("x2",)),
        TaskSpec(task_id="a1"),
        TaskSpec(task_id="a2", depends_on=("a1",)),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("a1", "a2", "x1", "x2", "x3"),
        layer_count=3,
    )


def test_deep_linear_chain_without_recursion() -> None:
    count = 2_000
    tasks_list: list[TaskSpec] = [TaskSpec(task_id="t_0000")]
    for idx in range(1, count):
        tasks_list.append(
            TaskSpec(task_id=f"t_{idx:04d}", depends_on=(f"t_{idx - 1:04d}",))
        )
    plan = compile_execution_plan(tuple(tasks_list), max_steps=100_000)
    assert len(plan.ordered_task_ids) == count
    assert plan.ordered_task_ids[0] == "t_0000"
    assert plan.ordered_task_ids[-1] == f"t_{count - 1:04d}"
    assert plan.layer_count == count


def test_empty_tasks_rejected() -> None:
    with pytest.raises(ValueError, match="empty"):
        compile_execution_plan(())


def test_duplicate_task_id_rejected() -> None:
    tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
    with pytest.raises(ValueError, match="'a'"):
        compile_execution_plan(tasks)


def test_self_loop_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
    with pytest.raises(ValueError, match="Self-loop.*'a'"):
        compile_execution_plan(tasks)


def test_unknown_dependency_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
    with pytest.raises(ValueError, match="'missing'"):
        compile_execution_plan(tasks)


@pytest.mark.parametrize(
    "include_acyclic_root",
    [False, True],
)
def test_multi_node_cycle_rejected(include_acyclic_root: bool) -> None:
    tasks_list = [
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("c",)),
        TaskSpec(task_id="c", depends_on=("a",)),
    ]
    if include_acyclic_root:
        tasks_list.append(TaskSpec(task_id="root"))
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(tuple(tasks_list))


@pytest.mark.parametrize(
    "bad_max_steps",
    [0, -1, 1_000_001, True, False],
)
def test_invalid_max_steps_rejected(bad_max_steps: object) -> None:
    tasks = (TaskSpec(task_id="a"),)
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=bad_max_steps)  # type: ignore[arg-type]


def test_execution_exceeding_max_steps_aborted() -> None:
    tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(5))
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=2)


def test_task_spec_schema_constraints_and_immutability() -> None:
    with pytest.raises(ValidationError):
        TaskSpec(task_id="")
    with pytest.raises(ValidationError):
        TaskSpec(task_id="x" * 129)
    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", depends_on=tuple(f"d{i}" for i in range(129)))
    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", extra_field=1)  # type: ignore[call-arg]

    spec = TaskSpec(task_id="a")
    with pytest.raises(ValidationError):
        spec.task_id = "b"  # type: ignore[misc]


def test_execution_plan_schema_constraints_and_immutability() -> None:
    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=0)
    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=1)  # type: ignore[call-arg]

    plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
    with pytest.raises(ValidationError):
        plan.layer_count = 2  # type: ignore[misc]
