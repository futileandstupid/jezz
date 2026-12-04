"""Unit tests for topo_planner contracts and bounded topological compilation."""

import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


def test_task_spec_valid_boundaries() -> None:
    t_min = TaskSpec(task_id="a")
    assert t_min.task_id == "a"
    assert t_min.depends_on == ()

    t_max = TaskSpec(
        task_id="x" * 128,
        depends_on=tuple(f"d{i}" for i in range(128)),
    )
    assert len(t_max.task_id) == 128
    assert len(t_max.depends_on) == 128

    with pytest.raises(ValidationError):
        t_min.task_id = "b"  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"task_id": ""},
        {"task_id": "x" * 129},
        {"task_id": "a", "depends_on": tuple(f"d{i}" for i in range(129))},
        {"task_id": "a", "unexpected": 123},
    ],
)
def test_task_spec_rejects_invalid_fields(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TaskSpec(**kwargs)


def test_execution_plan_contract_boundaries() -> None:
    plan = ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=1)
    assert plan.ordered_task_ids == ("a", "b")
    assert plan.layer_count == 1

    with pytest.raises(ValidationError):
        plan.layer_count = 2  # type: ignore[misc]

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=0)

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=True)  # type: ignore[call-arg]


def test_empty_tasks_rejected() -> None:
    with pytest.raises(ValueError, match="empty"):
        compile_execution_plan(())


@pytest.mark.parametrize("max_steps", [0, -5, 1_000_001])
def test_invalid_max_steps_rejected(max_steps: int) -> None:
    tasks = (TaskSpec(task_id="a"),)
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=max_steps)


def test_duplicate_task_id_rejected() -> None:
    tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
    with pytest.raises(ValueError, match="Duplicate task_id.*'a'"):
        compile_execution_plan(tasks)


def test_unknown_dependency_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
    with pytest.raises(ValueError, match="unknown task_id.*'missing'"):
        compile_execution_plan(tasks)


def test_self_loop_rejected() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
    with pytest.raises(ValueError, match="Self-loop.*'a'"):
        compile_execution_plan(tasks)


def test_two_node_cycle_rejected() -> None:
    tasks = (
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("a",)),
    )
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(tasks)


def test_three_node_cycle_rejected() -> None:
    tasks = (
        TaskSpec(task_id="root"),
        TaskSpec(task_id="a", depends_on=("c", "root")),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("b",)),
    )
    with pytest.raises(ValueError, match="cycle"):
        compile_execution_plan(tasks)


def test_max_steps_budget_exceeded() -> None:
    tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(5))
    with pytest.raises(ValueError, match="step budget exceeded"):
        compile_execution_plan(tasks, max_steps=3)


def test_lexicographically_smallest_kahn_order() -> None:
    tasks = (
        TaskSpec(task_id="c"),
        TaskSpec(task_id="d", depends_on=("b",)),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b"),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a", "b", "c", "d")
    assert plan.layer_count == 2


def test_duplicate_dependencies_deduplicated() -> None:
    tasks = (
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b", depends_on=("a", "a", "a")),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("a", "b")
    assert plan.layer_count == 2


def test_independent_tasks_layer_count_one() -> None:
    tasks = (TaskSpec(task_id="y"), TaskSpec(task_id="x"))
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("x", "y")
    assert plan.layer_count == 1


def test_diamond_dag_critical_path_depth() -> None:
    tasks = (
        TaskSpec(task_id="sink", depends_on=("mid", "right")),
        TaskSpec(task_id="mid", depends_on=("left",)),
        TaskSpec(task_id="right", depends_on=("root",)),
        TaskSpec(task_id="left", depends_on=("root",)),
        TaskSpec(task_id="root"),
    )
    plan = compile_execution_plan(tasks)
    assert plan.ordered_task_ids == ("root", "left", "mid", "right", "sink")
    assert plan.layer_count == 4


def test_deep_linear_chain_without_recursion_error() -> None:
    chain_length = 2_000
    tasks = tuple(
        TaskSpec(
            task_id=f"t{i:04d}",
            depends_on=() if i == 0 else (f"t{i - 1:04d}",),
        )
        for i in range(chain_length)
    )
    plan = compile_execution_plan(tasks)
    assert len(plan.ordered_task_ids) == chain_length
    assert plan.ordered_task_ids[0] == "t0000"
    assert plan.ordered_task_ids[-1] == "t1999"
    assert plan.layer_count == chain_length
