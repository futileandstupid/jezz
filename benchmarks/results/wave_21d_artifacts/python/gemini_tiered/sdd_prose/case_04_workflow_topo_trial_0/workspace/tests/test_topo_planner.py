from typing import Any

import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


def test_task_spec_valid_and_frozen() -> None:
    task = TaskSpec(task_id="a", depends_on=("b",))
    assert task.task_id == "a"
    assert task.depends_on == ("b",)

    with pytest.raises(ValidationError):
        task.task_id = "changed"  # type: ignore[misc]


def test_execution_plan_valid_and_frozen() -> None:
    plan = ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)
    assert plan.ordered_task_ids == ("a", "b")
    assert plan.layer_count == 2

    with pytest.raises(ValidationError):
        plan.layer_count = 3  # type: ignore[misc]


def test_task_spec_boundaries_and_extra_fields() -> None:
    assert TaskSpec(task_id="x").task_id == "x"
    assert TaskSpec(task_id="x" * 128).task_id == "x" * 128
    max_deps = tuple(f"d{i}" for i in range(128))
    assert len(TaskSpec(task_id="t", depends_on=max_deps).depends_on) == 128

    with pytest.raises(ValidationError):
        TaskSpec(task_id="")
    with pytest.raises(ValidationError):
        TaskSpec(task_id="x" * 129)
    with pytest.raises(ValidationError):
        TaskSpec(task_id="t", depends_on=tuple(f"d{i}" for i in range(129)))
    with pytest.raises(ValidationError):
        TaskSpec(task_id="t", extra_field=1)  # type: ignore[call-arg]


def test_execution_plan_validation_rules() -> None:
    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=0)
    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=1)  # type: ignore[call-arg]


def test_single_task_no_dependencies() -> None:
    plan = compile_execution_plan((TaskSpec(task_id="build"),))
    assert plan == ExecutionPlan(ordered_task_ids=("build",), layer_count=1)


def test_independent_tasks_deterministic_lex_order() -> None:
    plan1 = compile_execution_plan(
        (TaskSpec(task_id="zeta"), TaskSpec(task_id="alpha"), TaskSpec(task_id="mid"))
    )
    plan2 = compile_execution_plan(
        (TaskSpec(task_id="mid"), TaskSpec(task_id="zeta"), TaskSpec(task_id="alpha"))
    )
    expected = ExecutionPlan(ordered_task_ids=("alpha", "mid", "zeta"), layer_count=1)
    assert plan1 == expected
    assert plan2 == expected


def test_diamond_dag_tie_breaking_and_depth() -> None:
    tasks = (
        TaskSpec(task_id="d", depends_on=("b", "c")),
        TaskSpec(task_id="c", depends_on=("a",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="a"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c", "d"), layer_count=3)


def test_uneven_parallel_branches_critical_path_depth() -> None:
    tasks = (
        TaskSpec(task_id="e", depends_on=("c", "d")),
        TaskSpec(task_id="d", depends_on=("a",)),
        TaskSpec(task_id="c", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="a"),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(
        ordered_task_ids=("a", "b", "c", "d", "e"), layer_count=4
    )


def test_duplicate_dependency_entries_deduplicated() -> None:
    tasks = (
        TaskSpec(task_id="a"),
        TaskSpec(task_id="b", depends_on=("a", "a")),
    )
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


def test_reject_empty_tasks() -> None:
    with pytest.raises(ValueError, match="at least one"):
        compile_execution_plan(())


def test_reject_duplicate_task_id() -> None:
    with pytest.raises(ValueError, match="'a'"):
        compile_execution_plan((TaskSpec(task_id="a"), TaskSpec(task_id="a")))


def test_reject_unknown_dependency() -> None:
    with pytest.raises(ValueError, match="'missing'"):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("missing",)),))


def test_reject_self_loop() -> None:
    with pytest.raises(ValueError, match="Self-loop"):
        compile_execution_plan((TaskSpec(task_id="a", depends_on=("a",)),))


def test_reject_three_node_cycle() -> None:
    tasks = (
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("c",)),
        TaskSpec(task_id="c", depends_on=("a",)),
    )
    with pytest.raises(ValueError, match="Cycle"):
        compile_execution_plan(tasks)


def test_reject_partial_cycle_attached_to_root() -> None:
    tasks = (
        TaskSpec(task_id="root"),
        TaskSpec(task_id="x", depends_on=("root", "y")),
        TaskSpec(task_id="y", depends_on=("x",)),
    )
    with pytest.raises(ValueError, match="Cycle"):
        compile_execution_plan(tasks)


@pytest.mark.parametrize("bad_max_steps", [0, -5, 1_000_001, True, False, 10.5])
def test_reject_invalid_max_steps(bad_max_steps: Any) -> None:
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan((TaskSpec(task_id="a"),), max_steps=bad_max_steps)


def test_reject_execution_exceeding_max_steps() -> None:
    tasks = tuple(
        TaskSpec(task_id=f"t{i}", depends_on=(f"t{i - 1}",) if i > 0 else ())
        for i in range(10)
    )
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=5)


def test_deep_linear_chain_iterative_without_recursion_error() -> None:
    tasks = tuple(
        TaskSpec(task_id=f"t{i:04d}", depends_on=(f"t{i - 1:04d}",) if i > 0 else ())
        for i in range(2000)
    )
    plan = compile_execution_plan(tasks, max_steps=20_000)
    assert plan.layer_count == 2000
    assert plan.ordered_task_ids == tuple(f"t{i:04d}" for i in range(2000))
