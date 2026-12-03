import itertools
import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContracts:
    def test_task_spec_defaults_and_immutability(self) -> None:
        task = TaskSpec(task_id="a")
        assert task.task_id == "a"
        assert task.depends_on == ()
        with pytest.raises(ValidationError):
            task.task_id = "b"  # type: ignore[misc]

    def test_execution_plan_immutability_and_bounds(self) -> None:
        plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
        assert plan.ordered_task_ids == ("a",)
        assert plan.layer_count == 1
        with pytest.raises(ValidationError):
            plan.layer_count = 2  # type: ignore[misc]
        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=0)

    def test_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", extra_field=1)  # type: ignore[call-arg]
        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=1)  # type: ignore[call-arg]

    def test_task_id_and_depends_on_length_bounds(self) -> None:
        TaskSpec(task_id="x")
        TaskSpec(task_id="x" * 128, depends_on=("y",) * 128)
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")
        with pytest.raises(ValidationError):
            TaskSpec(task_id="x" * 129)
        with pytest.raises(ValidationError):
            TaskSpec(task_id="x", depends_on=("y",) * 129)


class TestTopologicalOrderingAndDepth:
    def test_independent_tasks_lexicographical_order(self) -> None:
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
            TaskSpec(task_id="d", depends_on=("b", "c")),
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("a", "b", "c", "d")
        assert plan.layer_count == 3

    def test_lexicographical_tie_breaking_on_newly_unlocked_task(self) -> None:
        tasks = (
            TaskSpec(task_id="b"),
            TaskSpec(task_id="c"),
            TaskSpec(task_id="a", depends_on=("b",)),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("b", "a", "c")
        assert plan.layer_count == 2

    def test_permutation_invariance(self) -> None:
        base = [
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="d", depends_on=("b", "c")),
        ]
        expected = compile_execution_plan(tuple(base))
        for perm in itertools.permutations(base):
            assert compile_execution_plan(perm) == expected

    def test_uneven_parallel_branches_critical_path(self) -> None:
        tasks = (
            TaskSpec(task_id="root"),
            TaskSpec(task_id="short", depends_on=("root",)),
            TaskSpec(task_id="mid1", depends_on=("root",)),
            TaskSpec(task_id="mid2", depends_on=("mid1",)),
            TaskSpec(task_id="sink", depends_on=("short", "mid2")),
        )
        plan = compile_execution_plan(tasks)
        assert plan.layer_count == 4

    def test_disconnected_components_depth(self) -> None:
        tasks = (
            TaskSpec(task_id="x1"),
            TaskSpec(task_id="y1"),
            TaskSpec(task_id="y2", depends_on=("y1",)),
            TaskSpec(task_id="y3", depends_on=("y2",)),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("x1", "y1", "y2", "y3")
        assert plan.layer_count == 3

    def test_duplicate_dependency_deduplication(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


class TestGraphIntegrityErrors:
    def test_empty_tasks_rejected(self) -> None:
        with pytest.raises(ValueError):
            compile_execution_plan(())

    def test_duplicate_task_id_rejected(self) -> None:
        tasks = (TaskSpec(task_id="dup"), TaskSpec(task_id="dup"))
        with pytest.raises(ValueError, match="dup"):
            compile_execution_plan(tasks)

    def test_unknown_dependency_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
        with pytest.raises(ValueError, match="missing"):
            compile_execution_plan(tasks)

    def test_self_loop_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
        with pytest.raises(ValueError, match="a"):
            compile_execution_plan(tasks)

    def test_two_node_cycle_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
        )
        with pytest.raises(ValueError, match="[Cc]ycle"):
            compile_execution_plan(tasks)

    def test_three_node_cycle_with_prefix_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="root"),
            TaskSpec(task_id="a", depends_on=("root", "c")),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        )
        with pytest.raises(ValueError, match="[Cc]ycle"):
            compile_execution_plan(tasks)


class TestStepBudgetAndIterativeExecution:
    @pytest.mark.parametrize("bad_steps", [0, -1, 1_000_001, True, False, 10.5])
    def test_invalid_max_steps_rejected(self, bad_steps: object) -> None:
        tasks = (TaskSpec(task_id="a"),)
        with pytest.raises(ValueError):
            compile_execution_plan(tasks, max_steps=bad_steps)  # type: ignore[arg-type]

    def test_abort_when_max_steps_exceeded(self) -> None:
        tasks = tuple(
            TaskSpec(task_id=f"t{i:02d}", depends_on=(f"t{i - 1:02d}",) if i > 0 else ())
            for i in range(20)
        )
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=5)

    def test_deep_chain_iterative_without_recursion_error(self) -> None:
        tasks = tuple(
            TaskSpec(task_id=f"t{i:04d}", depends_on=(f"t{i - 1:04d}",) if i > 0 else ())
            for i in range(2000)
        )
        plan = compile_execution_plan(tasks, max_steps=50_000)
        assert plan.layer_count == 2000
        assert len(plan.ordered_task_ids) == 2000
        assert plan.ordered_task_ids[0] == "t0000"
        assert plan.ordered_task_ids[-1] == "t1999"
