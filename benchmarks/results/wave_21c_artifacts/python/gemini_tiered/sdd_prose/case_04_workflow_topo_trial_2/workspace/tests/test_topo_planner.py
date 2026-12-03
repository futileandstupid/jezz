import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


def test_task_spec_defaults_and_immutability() -> None:
    task = TaskSpec(task_id="a")
    assert task.depends_on == ()
    with pytest.raises(ValidationError):
        task.task_id = "b"  # type: ignore[misc]


def test_contract_validation_bounds_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        TaskSpec(task_id="")
    with pytest.raises(ValidationError):
        TaskSpec(task_id="x" * 129)
    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", depends_on=("b",) * 129)
    with pytest.raises(ValidationError):
        TaskSpec(task_id="a", extra_field=1)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=0)
    with pytest.raises(ValidationError):
        ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=1)  # type: ignore[call-arg]


def test_independent_tasks_lexicographical_order() -> None:
    tasks = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))
    plan = compile_execution_plan(tasks)
    assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)


def test_lexicographical_kahn_tie_breaking_and_input_order_invariance() -> None:
    tasks = (
        TaskSpec(task_id="d", depends_on=("b", "c")),
        TaskSpec(task_id="b", depends_on=("a",)),
        TaskSpec(task_id="c"),
        TaskSpec(task_id="a"),
        TaskSpec(task_id="e"),
    )
    expected = ExecutionPlan(ordered_task_ids=("a", "b", "c", "d", "e"), layer_count=3)
    assert compile_execution_plan(tasks) == expected
    assert compile_execution_plan(tuple(reversed(tasks))) == expected


def test_critical_path_uneven_diamond() -> None:
    tasks = (
        TaskSpec(task_id="start"),
        TaskSpec(task_id="fast", depends_on=("start",)),
        TaskSpec(task_id="mid1", depends_on=("start",)),
        TaskSpec(task_id="mid2", depends_on=("mid1",)),
        TaskSpec(task_id="end", depends_on=("fast", "mid2")),
    )
    plan = compile_execution_plan(tasks)
    assert plan.layer_count == 4
    assert plan.ordered_task_ids == ("start", "fast", "mid1", "mid2", "end")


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


def test_reject_duplicate_task_ids() -> None:
    tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
    with pytest.raises(ValueError, match="'a'"):
        compile_execution_plan(tasks)


def test_reject_unknown_dependency() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
    with pytest.raises(ValueError, match="'missing'"):
        compile_execution_plan(tasks)


def test_reject_self_loop() -> None:
    tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
    with pytest.raises(ValueError, match="Self-loop"):
        compile_execution_plan(tasks)


def test_reject_multi_node_cycle_and_cycle_with_prefix() -> None:
    two_node = (
        TaskSpec(task_id="a", depends_on=("b",)),
        TaskSpec(task_id="b", depends_on=("a",)),
    )
    with pytest.raises(ValueError, match="Cycle"):
        compile_execution_plan(two_node)

    with_prefix = (
        TaskSpec(task_id="root"),
        TaskSpec(task_id="x", depends_on=("root", "z")),
        TaskSpec(task_id="y", depends_on=("x",)),
        TaskSpec(task_id="z", depends_on=("y",)),
    )
    with pytest.raises(ValueError, match="Cycle"):
        compile_execution_plan(with_prefix)


@pytest.mark.parametrize("bad_max_steps", [0, -5, 1_000_001, True, False])
def test_reject_invalid_max_steps(bad_max_steps: int | bool) -> None:
    tasks = (TaskSpec(task_id="a"),)
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=bad_max_steps)


def test_abort_when_max_steps_exceeded() -> None:
    tasks = tuple(
        TaskSpec(task_id=f"t{i}", depends_on=() if i == 0 else (f"t{i - 1}",))
        for i in range(10)
    )
    with pytest.raises(ValueError, match="max_steps"):
        compile_execution_plan(tasks, max_steps=5)


def test_deep_linear_chain_executes_iteratively() -> None:
    tasks = tuple(
        TaskSpec(task_id=f"t{i:04d}", depends_on=() if i == 0 else (f"t{i - 1:04d}",))
        for i in range(2_000)
    )
    plan = compile_execution_plan(tasks, max_steps=20_000)
    assert plan.layer_count == 2_000
    assert len(plan.ordered_task_ids) == 2_000
    assert plan.ordered_task_ids[0] == "t0000"
    assert plan.ordered_task_ids[-1] == "t1999"
