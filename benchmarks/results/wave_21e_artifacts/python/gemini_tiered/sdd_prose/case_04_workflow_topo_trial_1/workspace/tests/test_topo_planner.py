import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


def test_task_spec_valid_and_boundary_lengths() -> None:
    minimal = TaskSpec(task_id="a")
    assert minimal.task_id == "a"
    assert minimal.depends_on == ()

    max_id = "x" * 128
    max_deps = tuple(f"d{i}" for i in range(128))
    maximal = TaskSpec(task_id=max_id, depends_on=max_deps)
    assert len(maximal.task_id) == 128
    assert len(maximal.depends_on) == 128


def test_contracts_are_frozen_and_forbid_extra_fields() -> None:
    task = TaskSpec(task_id="a")
    with pytest.raises(ValidationError):
        task.task_id = "b"  # type: ignore[misc]

    plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
    with pytest.raises(ValidationError):
        plan.layer_count = 2  # type: ignore[misc]

    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", unexpected=1)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=True)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"task_id": ""},
        {"task_id": "x" * 129},
        {"task_id": "a", "depends_on": ("d",) * 129},
    ],
)
def test_task_spec_rejects_invalid_bounds(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TaskSpec.model_validate(kwargs)


def test_execution_plan_rejects_invalid_layer_count() -> None:
    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=0)


def test_single_task_plan() -> None:
    plan = compile_execution_plan((TaskSpec(task_id="solo"),))
    assert plan == ExecutionPlan(ordered_task_ids=("solo",), layer_count=1)


def test_independent_tasks_lexicographical_order() -> None:
    tasks = (
        TaskSpec(task_id="charlie"),
        TaskSpec(task_id="alpha"),
        TaskSpec(task_id="bravo"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("alpha", "bravo", "charlie"),
        layer_count=1,
    )


def test_diamond_dag_ordering_and_layer_count() -> None:
    tasks = (
        TaskSpec(task_id="d", depends_on=("b", "c")),
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="a"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("a", "b", "c", "d"),
        layer_count=3,
    )


def test_lexicographical_tie_breaking_unlocks_smaller_task() -> None:
    tasks = (
        TaskSpec(task_id="z"),
        TaskSpec(task_id="m"),
        TaskSpec(task_id="a", depends_on=("m",)),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("m", "a", "z"),
        layer_count=2,
    )


def test_asymmetric_dag_critical_path_depth() -> None:
    tasks = (
        TaskSpec(task_id="root"),
        TaskSpec(task_id="short", depends_on=("root",)),
        TaskSpec(task_id="b1", depends_on=("root",)),
        TaskSpec(task_id="b2", depends_on=("b1",)),
        TaskSpec(task_id="b3", depends_on=("b2",)),
        TaskSpec(task_id="sink", depends_on=("short", "b3")),
    )
    plan = compile_execution_plan(tasks)
    assert plan.layer_count == 5
    assert plan.ordered_task_ids[0] == "root"
    assert plan.ordered_task_ids[-1] == "sink"


def test_duplicate_dependency_entries_are_deduplicated() -> None:
    tasks = (
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b", depends_on=("a", "a")),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


def test_empty_tasks_rejected() -> None:
    with pytest.raises(ValueError, match="empty"):
        compile_execution_plan(())


def test_duplicate_task_id_rejected() -> None:
    tasks = (TaskSpec(task_id="dup"), TaskSpec(task_id="dup"))
    with pytest.raises(ValueError, match="dup"):
        compile_execution_plan(tasks)


def test_unknown_dependency_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
    with pytest.raises(ValueError, match="missing"):
        compile_execution_plan(tasks)


def test_self_loop_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
    with pytest.raises(ValueError, match="a"):
        compile_execution_plan(tasks)


def test_two_node_cycle_rejected() -> None:
    tasks = (
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("a",)),
    )
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(tasks)


def test_three_node_cycle_and_disconnected_cycle_rejected() -> None:
    cycle_tasks = (
        TaskSpec(task_id="a", depends_on=("c",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("b",)),
    )
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(cycle_tasks)

    mixed_tasks = (
        TaskSpec(task_id="ok1"),
        TaskSpec(task_id="ok2", depends_on=("ok1",)),
        TaskSpec(task_id="x", depends_on=("y",)),
        TaskSpec(task_id="y", depends_on=("x",)),
    )
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(mixed_tasks)


@pytest.mark.parametrize("bad_max_steps", [0, -5, 1_000_001, True, False])
def test_invalid_max_steps_rejected(bad_max_steps: object) -> None:
    tasks = (TaskSpec(task_id="a"),)
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=bad_max_steps)  # type: ignore[arg-type]


def test_step_budget_exhaustion_rejected() -> None:
    tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(5))
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=2)


def test_deep_linear_chain_computes_layer_count_without_recursion_error() -> None:
    tasks = tuple(
        TaskSpec(task_id=f"t{i:04d}", depends_on=() if i == 0 else (f"t{i - 1:04d}",))
        for i in range(2000)
    )
    plan = compile_execution_plan(tasks, max_steps=100_000)
    assert plan.layer_count == 2000
    assert plan.ordered_task_ids[0] == "t0000"
    assert plan.ordered_task_ids[-1] == "t1999"
