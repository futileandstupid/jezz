"""Unit tests for topo_planner."""

from pydantic import ValidationError
import pytest

from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan


def test_task_spec_validation() -> None:
    spec = TaskSpec(task_id="build")
    assert spec.task_id == "build"
    assert spec.depends_on == ()

    with pytest.raises(ValidationError):
        spec.task_id = "other"  # type: ignore[misc]

    with pytest.raises(ValidationError):
        TaskSpec(task_id="")

    with pytest.raises(ValidationError):
        TaskSpec(task_id="x" * 129)

    with pytest.raises(ValidationError):
        TaskSpec(task_id="ok", depends_on=("d",) * 129)

    with pytest.raises(ValidationError):
        TaskSpec(task_id="ok", unknown=1)  # type: ignore[call-arg]


def test_execution_plan_validation() -> None:
    plan = ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)
    assert plan.ordered_task_ids == ("a", "b")
    assert plan.layer_count == 2

    with pytest.raises(ValidationError):
        plan.layer_count = 3  # type: ignore[misc]

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=0)

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=True)  # type: ignore[call-arg]


def test_linear_chain_reverse_order() -> None:
    tasks = (
        TaskSpec(task_id="C", depends_on=("B",)),
        TaskSpec(task_id="B", depends_on=("A",)),
        TaskSpec(task_id="A"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("A", "B", "C"), layer_count=3)


def test_diamond_dag_lexicographical_tie_break() -> None:
    tasks = (
        TaskSpec(task_id="end", depends_on=("branch_z", "branch_a")),
        TaskSpec(task_id="branch_z", depends_on=("start",)),
        TaskSpec(task_id="branch_a", depends_on=("start",)),
        TaskSpec(task_id="start"),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("start", "branch_a", "branch_z", "end")
    assert plan.layer_count == 3


def test_disconnected_tasks_layer_count_one() -> None:
    tasks = (
        TaskSpec(task_id="delta"),
        TaskSpec(task_id="alpha"),
        TaskSpec(task_id="charlie"),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("alpha", "charlie", "delta")
    assert plan.layer_count == 1


def test_duplicate_dependency_entries_deduplicated() -> None:
    tasks = (
        TaskSpec(task_id="A"),
        TaskSpec(task_id="B", depends_on=("A", "A", "A")),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("A", "B"), layer_count=2)


def test_deep_chain_no_recursion_error() -> None:
    count = 2_000
    tasks = tuple(
        TaskSpec(task_id=f"t_{i:04d}", depends_on=() if i == 0 else (f"t_{i - 1:04d}",))
        for i in range(count)
    )
    plan = compile_execution_plan(tasks, max_steps=20_000)
    assert len(plan.ordered_task_ids) == count
    assert plan.layer_count == count


def test_empty_tasks_rejected() -> None:
    with pytest.raises(ValueError, match="empty"):
        compile_execution_plan(())


def test_duplicate_task_id_rejected() -> None:
    tasks = (
        TaskSpec(task_id="build"),
        TaskSpec(task_id="build"),
    )
    with pytest.raises(ValueError, match="build"):
        compile_execution_plan(tasks)


def test_unknown_dependency_rejected() -> None:
    tasks = (TaskSpec(task_id="deploy", depends_on=("missing_task",)),)
    with pytest.raises(ValueError, match="missing_task"):
        compile_execution_plan(tasks)


def test_self_loop_rejected() -> None:
    tasks = (TaskSpec(task_id="lint", depends_on=("lint",)),)
    with pytest.raises(ValueError, match="lint"):
        compile_execution_plan(tasks)


@pytest.mark.parametrize(
    "tasks",
    [
        (
            TaskSpec(task_id="A", depends_on=("B",)),
            TaskSpec(task_id="B", depends_on=("A",)),
        ),
        (
            TaskSpec(task_id="A", depends_on=("C",)),
            TaskSpec(task_id="B", depends_on=("A",)),
            TaskSpec(task_id="C", depends_on=("B",)),
        ),
    ],
)
def test_cycle_rejected(tasks: tuple[TaskSpec, ...]) -> None:
    with pytest.raises(ValueError, match="Cycle"):
        compile_execution_plan(tasks)


@pytest.mark.parametrize("bad_max_steps", [0, -1, 1_000_001, True, False])
def test_invalid_max_steps_rejected(bad_max_steps: object) -> None:
    tasks = (TaskSpec(task_id="A"),)
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=bad_max_steps)  # type: ignore[arg-type]


def test_max_steps_exhaustion_rejected() -> None:
    tasks = tuple(TaskSpec(task_id=f"task_{i}") for i in range(10))
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=3)
