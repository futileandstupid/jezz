"""Unit tests for topo_planner contracts and planner."""

from pydantic import ValidationError
import pytest

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


def test_single_dependency_free_task() -> None:
    plan = compile_execution_plan((TaskSpec(task_id="build"),))
    assert plan == ExecutionPlan(ordered_task_ids=("build",), layer_count=1)


def test_lexicographically_smallest_kahn_order_and_permutation_invariance() -> None:
    tasks = (
        TaskSpec(task_id="z"),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="m", depends_on=("z",)),
        TaskSpec(task_id="b", depends_on=("a",)),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a", "b", "z", "m")
    assert plan.layer_count == 2

    reversed_plan = compile_execution_plan(tuple(reversed(tasks)))
    assert reversed_plan == plan


def test_diamond_dag_critical_path_depth() -> None:
    tasks = (
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="d", depends_on=("b", "c")),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a", "b", "c", "d")
    assert plan.layer_count == 3


def test_duplicate_depends_on_entries_on_single_task() -> None:
    tasks = (
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b", depends_on=("a", "a", "a")),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a", "b")
    assert plan.layer_count == 2


def test_task_spec_validation_errors() -> None:
    with pytest.raises(ValidationError):
        TaskSpec(task_id="")

    with pytest.raises(ValidationError):
        TaskSpec(task_id="x" * 129)

    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", depends_on=tuple(f"d{i}" for i in range(129)))

    with pytest.raises(ValidationError):
        TaskSpec.model_validate({"task_id": "a", "unexpected": 123})


def test_reject_empty_tasks() -> None:
    with pytest.raises(ValueError, match="empty"):
        compile_execution_plan(())


def test_reject_duplicate_task_ids() -> None:
    tasks = (TaskSpec(task_id="dup"), TaskSpec(task_id="dup"))
    with pytest.raises(ValueError, match="Duplicate task_id"):
        compile_execution_plan(tasks)


def test_reject_unknown_dependency() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
    with pytest.raises(ValueError, match="unknown task"):
        compile_execution_plan(tasks)


def test_reject_self_loop() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
    with pytest.raises(ValueError, match="Self-loop"):
        compile_execution_plan(tasks)


def test_reject_two_node_cycle() -> None:
    tasks = (
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("a",)),
    )
    with pytest.raises(ValueError, match="Cycle detected"):
        compile_execution_plan(tasks)


def test_reject_three_node_cycle() -> None:
    tasks = (
        TaskSpec(task_id="a", depends_on=("c",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("b",)),
    )
    with pytest.raises(ValueError, match="Cycle detected"):
        compile_execution_plan(tasks)


def test_reject_invalid_max_steps_bounds() -> None:
    tasks = (TaskSpec(task_id="a"),)
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=0)

    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=1_000_001)


def test_abort_when_exceeding_max_steps() -> None:
    tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(5))
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=3)


def test_deep_linear_chain_without_recursion_error() -> None:
    tasks = tuple(
        TaskSpec(
            task_id=f"t{i:04d}",
            depends_on=() if i == 0 else (f"t{i - 1:04d}",),
        )
        for i in range(2_500)
    )
    plan = compile_execution_plan(tasks, max_steps=10_000)
    assert len(plan.ordered_task_ids) == 2_500
    assert plan.ordered_task_ids[0] == "t0000"
    assert plan.ordered_task_ids[-1] == "t2499"
    assert plan.layer_count == 2_500
