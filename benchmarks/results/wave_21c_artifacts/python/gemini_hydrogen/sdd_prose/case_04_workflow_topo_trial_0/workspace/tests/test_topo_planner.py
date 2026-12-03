import pytest
from pydantic import ValidationError

from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan


def test_task_spec_validation_and_immutability() -> None:
    task = TaskSpec(task_id="build")
    assert task.task_id == "build"
    assert task.depends_on == ()

    with pytest.raises(ValidationError):
        task.task_id = "other"  # type: ignore[misc]

    with pytest.raises(ValidationError):
        TaskSpec(task_id="")

    with pytest.raises(ValidationError):
        TaskSpec(task_id="x" * 129)

    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", depends_on=tuple(f"d{i}" for i in range(129)))

    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", extra_field="nope")  # type: ignore[call-arg]


def test_execution_plan_validation_and_immutability() -> None:
    plan = ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)
    assert plan.ordered_task_ids == ("a", "b")
    assert plan.layer_count == 2

    with pytest.raises(ValidationError):
        plan.layer_count = 3  # type: ignore[misc]

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=0)

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra=1)  # type: ignore[call-arg]


def test_valid_dag_lexicographical_kahn_order_and_depth() -> None:
    tasks = (
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b", depends_on=()),
        TaskSpec(task_id="a", depends_on=()),
        TaskSpec(task_id="d", depends_on=("b", "c")),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c", "d"), layer_count=3)


def test_independent_tasks_layer_count_one() -> None:
    tasks = (
        TaskSpec(task_id="zeta"),
        TaskSpec(task_id="alpha"),
        TaskSpec(task_id="mu"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("alpha", "mu", "zeta"),
        layer_count=1,
    )


def test_duplicate_dependency_entries_deduplicated() -> None:
    tasks = (
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b", depends_on=("a", "a")),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


def test_deep_linear_chain_iterative_without_recursion_error() -> None:
    count = 2500
    tasks = tuple(
        TaskSpec(
            task_id=f"t{i:04d}",
            depends_on=() if i == 0 else (f"t{i - 1:04d}",),
        )
        for i in range(count)
    )
    plan = compile_execution_plan(tasks)
    assert len(plan.ordered_task_ids) == count
    assert plan.ordered_task_ids[0] == "t0000"
    assert plan.ordered_task_ids[-1] == "t2499"
    assert plan.layer_count == count


def test_empty_tasks_rejected() -> None:
    with pytest.raises(ValueError, match="empty"):
        compile_execution_plan(())


@pytest.mark.parametrize("max_steps", [0, -5, 1_000_001])
def test_out_of_range_max_steps_rejected(max_steps: int) -> None:
    tasks = (TaskSpec(task_id="a"),)
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=max_steps)


def test_duplicate_task_id_rejected() -> None:
    tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a", depends_on=()))
    with pytest.raises(ValueError, match="Duplicate task_id"):
        compile_execution_plan(tasks)


def test_unknown_depends_on_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
    with pytest.raises(ValueError, match="unknown task"):
        compile_execution_plan(tasks)


def test_self_loop_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
    with pytest.raises(ValueError, match="Self-loop"):
        compile_execution_plan(tasks)


def test_two_node_cycle_rejected() -> None:
    tasks = (
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("a",)),
    )
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(tasks)


def test_three_node_cycle_with_root_rejected() -> None:
    tasks = (
        TaskSpec(task_id="root"),
        TaskSpec(task_id="x", depends_on=("root", "z")),
        TaskSpec(task_id="y", depends_on=("x",)),
        TaskSpec(task_id="z", depends_on=("y",)),
    )
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(tasks)


def test_max_steps_exhaustion_rejected() -> None:
    tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(5))
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=2)
