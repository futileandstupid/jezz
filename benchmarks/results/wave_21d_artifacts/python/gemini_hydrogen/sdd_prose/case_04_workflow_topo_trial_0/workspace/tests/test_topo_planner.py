import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContracts:
    def test_task_spec_rejects_empty_and_overlong_task_id(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a" * 129)
        valid = TaskSpec(task_id="a" * 128)
        assert len(valid.task_id) == 128

    def test_task_spec_rejects_overlong_depends_on(self) -> None:
        deps = tuple(f"t{i}" for i in range(129))
        with pytest.raises(ValidationError):
            TaskSpec(task_id="root", depends_on=deps)
        valid_deps = tuple(f"t{i}" for i in range(128))
        valid = TaskSpec(task_id="root", depends_on=valid_deps)
        assert len(valid.depends_on) == 128

    def test_models_forbid_extra_fields_and_are_frozen(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", extra_field="nope")  # type: ignore[call-arg]
        with pytest.raises(ValidationError):
            ExecutionPlan(
                ordered_task_ids=("a",),
                layer_count=1,
                extra_field="nope",  # type: ignore[call-arg]
            )

        spec = TaskSpec(task_id="a")
        with pytest.raises(ValidationError):
            spec.task_id = "b"  # type: ignore[misc]

        plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
        with pytest.raises(ValidationError):
            plan.layer_count = 2  # type: ignore[misc]


class TestValidPlanning:
    def test_single_task_no_dependencies(self) -> None:
        plan = compile_execution_plan((TaskSpec(task_id="alpha"),))
        assert plan == ExecutionPlan(ordered_task_ids=("alpha",), layer_count=1)

    def test_multiple_independent_tasks_lexicographical_order(self) -> None:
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

    def test_diamond_dag(self) -> None:
        tasks = (
            TaskSpec(task_id="d", depends_on=("c", "b")),
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("a", "b", "c", "d"),
            layer_count=3,
        )

    def test_asymmetric_dag_critical_path_depth(self) -> None:
        tasks = (
            TaskSpec(task_id="f", depends_on=("e",)),
            TaskSpec(task_id="e"),
            TaskSpec(task_id="d", depends_on=("c",)),
            TaskSpec(task_id="c", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan.layer_count == 4
        assert plan.ordered_task_ids == ("a", "b", "c", "d", "e", "f")

    def test_duplicate_dependencies_are_deduplicated(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)

    def test_deep_linear_chain_iterative_without_recursion_limit(self) -> None:
        n = 2_000
        tasks = tuple(
            TaskSpec(
                task_id=f"t{i:04d}",
                depends_on=() if i == 0 else (f"t{i - 1:04d}",),
            )
            for i in range(n)
        )
        plan = compile_execution_plan(tasks, max_steps=10_000)
        assert plan.layer_count == n
        assert plan.ordered_task_ids[0] == "t0000"
        assert plan.ordered_task_ids[-1] == f"t{n - 1:04d}"


class TestValidationAndBounds:
    def test_empty_tasks_rejected(self) -> None:
        with pytest.raises(ValueError):
            compile_execution_plan(())

    def test_duplicate_task_id_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
        with pytest.raises(ValueError):
            compile_execution_plan(tasks)

    def test_unknown_dependency_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
        with pytest.raises(ValueError):
            compile_execution_plan(tasks)

    def test_self_loop_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
        with pytest.raises(ValueError):
            compile_execution_plan(tasks)

    def test_two_node_cycle_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
        )
        with pytest.raises(ValueError):
            compile_execution_plan(tasks)

    def test_three_node_cycle_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("c",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        )
        with pytest.raises(ValueError):
            compile_execution_plan(tasks)

    @pytest.mark.parametrize("bad_max_steps", [0, -1, 1_000_001])
    def test_invalid_max_steps_bounds_rejected(self, bad_max_steps: int) -> None:
        with pytest.raises(ValueError):
            compile_execution_plan(
                (TaskSpec(task_id="a"),),
                max_steps=bad_max_steps,
            )

    def test_valid_boundary_max_steps(self) -> None:
        single = (TaskSpec(task_id="a"),)
        plan_max = compile_execution_plan(single, max_steps=1_000_000)
        assert plan_max.ordered_task_ids == ("a",)

        with pytest.raises(ValueError, match="max_steps budget"):
            compile_execution_plan(single, max_steps=1)

    def test_execution_exceeding_max_steps_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        )
        with pytest.raises(ValueError, match="max_steps budget"):
            compile_execution_plan(tasks, max_steps=2)
