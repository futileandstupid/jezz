"""Unit tests for topo_planner."""

from pydantic import ValidationError
import pytest

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContractValidation:
    """Tests for TaskSpec and ExecutionPlan Pydantic contract enforcement."""

    def test_empty_task_id_rejected(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")

    def test_overlong_task_id_rejected(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a" * 129)

    def test_too_many_dependencies_rejected(self) -> None:
        deps = tuple(f"task_{i}" for i in range(129))
        with pytest.raises(ValidationError):
            TaskSpec(task_id="root", depends_on=deps)

    def test_extra_fields_forbidden_on_task_spec(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", unexpected="value")  # type: ignore[call-arg]

    def test_extra_fields_forbidden_on_execution_plan(self) -> None:
        with pytest.raises(ValidationError):
            ExecutionPlan(
                ordered_task_ids=("a",),
                layer_count=1,
                extra_field=True,  # type: ignore[call-arg]
            )


class TestNormalScheduling:
    """Tests for deterministic Kahn ordering and critical-path depth."""

    def test_single_task_no_dependencies(self) -> None:
        plan = compile_execution_plan((TaskSpec(task_id="build"),))
        assert plan == ExecutionPlan(ordered_task_ids=("build",), layer_count=1)

    def test_disconnected_tasks_lexicographical_order(self) -> None:
        tasks = (
            TaskSpec(task_id="c"),
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b"),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)

    def test_lexicographical_kahn_tie_breaking(self) -> None:
        tasks = (
            TaskSpec(task_id="c"),
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("c",)),
            TaskSpec(task_id="d", depends_on=("a", "b")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("a", "c", "b", "d"),
            layer_count=3,
        )

    def test_diamond_dag_critical_path_depth(self) -> None:
        tasks = (
            TaskSpec(task_id="start"),
            TaskSpec(task_id="left", depends_on=("start",)),
            TaskSpec(task_id="right", depends_on=("left",)),
            TaskSpec(task_id="join", depends_on=("start", "right")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("start", "left", "right", "join"),
            layer_count=4,
        )

    def test_duplicate_dependencies_deduplicated(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


class TestGraphIntegrityAndCycles:
    """Tests for graph validation and cycle detection."""

    def test_empty_tasks_rejected(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            compile_execution_plan(())

    def test_duplicate_task_id_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
        with pytest.raises(ValueError, match="Duplicate"):
            compile_execution_plan(tasks)

    def test_unknown_dependency_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
        with pytest.raises(ValueError, match="unknown"):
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


class TestBoundedExecution:
    """Tests for max_steps bounds and iterative depth calculation."""

    @pytest.mark.parametrize("bad_max_steps", [0, -5, 1_000_001, True, False])
    def test_invalid_max_steps_rejected(self, bad_max_steps: int) -> None:
        tasks = (TaskSpec(task_id="a"),)
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=bad_max_steps)

    def test_execution_exceeding_max_steps_rejected(self) -> None:
        tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(5))
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=3)

    def test_deep_linear_chain_runs_iteratively(self) -> None:
        chain_length = 2_000
        tasks = tuple(
            TaskSpec(task_id=f"t_{i:04d}", depends_on=() if i == 0 else (f"t_{i - 1:04d}",))
            for i in range(chain_length)
        )
        plan = compile_execution_plan(tasks, max_steps=chain_length)
        assert len(plan.ordered_task_ids) == chain_length
        assert plan.layer_count == chain_length
