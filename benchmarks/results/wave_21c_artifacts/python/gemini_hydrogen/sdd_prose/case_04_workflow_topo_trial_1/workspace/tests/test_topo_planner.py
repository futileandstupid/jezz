from typing import Any

import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContracts:
    def test_task_spec_valid_and_frozen(self) -> None:
        task = TaskSpec(task_id="a", depends_on=("b",))
        assert task.task_id == "a"
        assert task.depends_on == ("b",)
        with pytest.raises(ValidationError):
            setattr(task, "task_id", "c")

    def test_task_spec_task_id_length_bounds(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")
        with pytest.raises(ValidationError):
            TaskSpec(task_id="x" * 129)
        valid = TaskSpec(task_id="x" * 128)
        assert len(valid.task_id) == 128

    def test_task_spec_depends_on_max_length(self) -> None:
        deps = tuple(f"t{i}" for i in range(129))
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", depends_on=deps)
        valid = TaskSpec(task_id="a", depends_on=deps[:128])
        assert len(valid.depends_on) == 128

    def test_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec.model_validate({"task_id": "a", "unexpected": "value"})
        with pytest.raises(ValidationError):
            ExecutionPlan.model_validate(
                {
                    "ordered_task_ids": ("a",),
                    "layer_count": 1,
                    "extra_field": True,
                }
            )

    def test_execution_plan_frozen(self) -> None:
        plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
        with pytest.raises(ValidationError):
            setattr(plan, "layer_count", 2)


class TestCompileExecutionPlan:
    def test_deterministic_lexicographical_kahn_ordering(self) -> None:
        tasks = (
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="b"),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=2)

    def test_diamond_dag_with_independent_task(self) -> None:
        tasks = (
            TaskSpec(task_id="d", depends_on=("b", "c")),
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="e"),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("a", "b", "c", "d", "e")
        assert plan.layer_count == 3

    def test_all_independent_tasks_layer_count_one(self) -> None:
        tasks = (
            TaskSpec(task_id="z"),
            TaskSpec(task_id="m"),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("a", "m", "z")
        assert plan.layer_count == 1

    def test_single_task_dag(self) -> None:
        plan = compile_execution_plan((TaskSpec(task_id="only"),))
        assert plan == ExecutionPlan(ordered_task_ids=("only",), layer_count=1)

    def test_duplicate_dependencies_within_task_deduplicated(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a", "a")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)

    def test_empty_tasks_rejected(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            compile_execution_plan(())

    def test_duplicate_task_id_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
        with pytest.raises(ValueError, match="duplicate"):
            compile_execution_plan(tasks)

    def test_unknown_dependency_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
        with pytest.raises(ValueError, match="unknown dependency"):
            compile_execution_plan(tasks)

    def test_self_loop_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
        with pytest.raises(ValueError, match="self-loop"):
            compile_execution_plan(tasks)

    def test_two_node_cycle_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
        )
        with pytest.raises(ValueError, match="cycle"):
            compile_execution_plan(tasks)

    def test_three_node_cycle_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("c",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        )
        with pytest.raises(ValueError, match="cycle"):
            compile_execution_plan(tasks)

    def test_execution_exceeding_max_steps_rejected(self) -> None:
        tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(5))
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=3)

    @pytest.mark.parametrize(
        "bad_max_steps",
        [0, -1, 1_000_001, True, False, "10"],
    )
    def test_invalid_max_steps_rejected(self, bad_max_steps: Any) -> None:
        tasks = (TaskSpec(task_id="a"),)
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=bad_max_steps)

    def test_deep_linear_chain_iterative_depth(self) -> None:
        count = 1500
        tasks = tuple(
            TaskSpec(task_id=f"t{i:04d}", depends_on=(f"t{i - 1:04d}",))
            if i > 0
            else TaskSpec(task_id="t0000")
            for i in range(count)
        )
        plan = compile_execution_plan(tasks, max_steps=10_000)
        assert len(plan.ordered_task_ids) == count
        assert plan.ordered_task_ids[0] == "t0000"
        assert plan.ordered_task_ids[-1] == "t1499"
        assert plan.layer_count == count
