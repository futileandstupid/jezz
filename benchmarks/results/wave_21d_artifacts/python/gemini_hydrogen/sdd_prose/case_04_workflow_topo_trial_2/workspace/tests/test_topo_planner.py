from itertools import permutations
from typing import Any

import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContracts:
    def test_task_spec_defaults_and_immutability(self) -> None:
        spec = TaskSpec(task_id="a")
        assert spec.task_id == "a"
        assert spec.depends_on == ()
        with pytest.raises(ValidationError):
            spec.task_id = "b"  # type: ignore[misc]

    def test_task_spec_rejects_empty_and_too_long_task_id(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")
        with pytest.raises(ValidationError):
            TaskSpec(task_id="x" * 129)

    def test_task_spec_rejects_too_many_dependencies(self) -> None:
        deps = tuple(f"t{i}" for i in range(129))
        with pytest.raises(ValidationError):
            TaskSpec(task_id="root", depends_on=deps)

    def test_task_spec_rejects_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec.model_validate({"task_id": "a", "unexpected": 1})

    def test_execution_plan_validation_and_immutability(self) -> None:
        plan = ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)
        assert plan.ordered_task_ids == ("a", "b")
        assert plan.layer_count == 2
        with pytest.raises(ValidationError):
            plan.layer_count = 3  # type: ignore[misc]
        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=0)
        with pytest.raises(ValidationError):
            ExecutionPlan.model_validate(
                {"ordered_task_ids": ("a",), "layer_count": 1, "extra": True}
            )


class TestTopologicalPlanning:
    def test_valid_dag_lexicographical_order_and_layer_count(self) -> None:
        tasks = (
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="b"),
            TaskSpec(task_id="a"),
            TaskSpec(task_id="d", depends_on=("b", "c")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("a", "b", "c", "d"),
            layer_count=3,
        )

    def test_determinism_across_all_input_permutations(self) -> None:
        base_tasks = (
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="b"),
            TaskSpec(task_id="a"),
            TaskSpec(task_id="d", depends_on=("b", "c")),
        )
        expected = ExecutionPlan(
            ordered_task_ids=("a", "b", "c", "d"),
            layer_count=3,
        )
        for perm in permutations(base_tasks):
            assert compile_execution_plan(perm) == expected

    def test_independent_tasks(self) -> None:
        tasks = (
            TaskSpec(task_id="z"),
            TaskSpec(task_id="m"),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("a", "m", "z"),
            layer_count=1,
        )

    def test_duplicate_dependencies_within_task_are_deduplicated(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a", "a")),
            TaskSpec(task_id="c", depends_on=("b", "a", "b")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("a", "b", "c"),
            layer_count=3,
        )

    def test_deep_linear_chain_iterative_without_recursion_error(self) -> None:
        chain_len = 2000
        tasks = tuple(
            TaskSpec(task_id=f"t{i:04d}", depends_on=(f"t{i - 1:04d}",))
            if i > 0
            else TaskSpec(task_id=f"t{i:04d}")
            for i in range(chain_len)
        )
        plan = compile_execution_plan(tasks, max_steps=50_000)
        assert plan.layer_count == chain_len
        assert len(plan.ordered_task_ids) == chain_len
        assert plan.ordered_task_ids[0] == "t0000"
        assert plan.ordered_task_ids[-1] == "t1999"


class TestValidationAndBounds:
    def test_empty_tasks_rejected(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            compile_execution_plan(())

    def test_duplicate_task_id_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a", depends_on=()))
        with pytest.raises(ValueError, match="Duplicate task_id"):
            compile_execution_plan(tasks)

    def test_unknown_dependency_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
        with pytest.raises(ValueError, match="unknown task"):
            compile_execution_plan(tasks)

    def test_self_loop_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
        with pytest.raises(ValueError, match="Self-loop"):
            compile_execution_plan(tasks)

    def test_two_node_cycle_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
        )
        with pytest.raises(ValueError, match="Cycle"):
            compile_execution_plan(tasks)

    def test_three_node_cycle_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("c",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        )
        with pytest.raises(ValueError, match="Cycle"):
            compile_execution_plan(tasks)

    @pytest.mark.parametrize(
        "bad_max_steps",
        [0, -1, 1_000_001, True, False, 1.5, "10"],
    )
    def test_invalid_max_steps_rejected(self, bad_max_steps: Any) -> None:
        tasks = (TaskSpec(task_id="a"),)
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=bad_max_steps)

    def test_max_steps_exhaustion_during_traversal_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        )
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=5)
