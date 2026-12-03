import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContracts:
    def test_task_spec_defaults_and_boundaries(self) -> None:
        minimal = TaskSpec(task_id="a")
        assert minimal.depends_on == ()

        max_id = "x" * 128
        max_deps = tuple(f"d{i}" for i in range(128))
        maximal = TaskSpec(task_id=max_id, depends_on=max_deps)
        assert len(maximal.task_id) == 128
        assert len(maximal.depends_on) == 128

    def test_task_spec_rejects_invalid_lengths(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")
        with pytest.raises(ValidationError):
            TaskSpec(task_id="x" * 129)
        with pytest.raises(ValidationError):
            TaskSpec(task_id="valid", depends_on=tuple(f"d{i}" for i in range(129)))

    def test_extra_fields_forbidden_and_frozen(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec.model_validate({"task_id": "a", "unknown": 1})
        with pytest.raises(ValidationError):
            ExecutionPlan.model_validate(
                {"ordered_task_ids": ("a",), "layer_count": 1, "extra": True}
            )

        spec = TaskSpec(task_id="a")
        with pytest.raises(ValidationError):
            setattr(spec, "task_id", "b")

        plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
        with pytest.raises(ValidationError):
            setattr(plan, "layer_count", 2)


class TestOrderingAndDepth:
    def test_single_independent_task(self) -> None:
        plan = compile_execution_plan((TaskSpec(task_id="build"),))
        assert plan == ExecutionPlan(ordered_task_ids=("build",), layer_count=1)

    def test_multiple_independent_tasks_sorted_lexicographically(self) -> None:
        tasks = (
            TaskSpec(task_id="zeta"),
            TaskSpec(task_id="alpha"),
            TaskSpec(task_id="mid"),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("alpha", "mid", "zeta"),
            layer_count=1,
        )

    def test_branching_dag_lexicographically_smallest_kahn_order(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("d",)),
            TaskSpec(task_id="c"),
            TaskSpec(task_id="d"),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("c", "d", "b", "a"),
            layer_count=3,
        )
        # Permutation invariance
        reversed_plan = compile_execution_plan(tuple(reversed(tasks)))
        assert reversed_plan == plan

    def test_diamond_dag_critical_path_depth(self) -> None:
        tasks = (
            TaskSpec(task_id="start"),
            TaskSpec(task_id="fast", depends_on=("start",)),
            TaskSpec(task_id="slow1", depends_on=("start",)),
            TaskSpec(task_id="slow2", depends_on=("slow1",)),
            TaskSpec(task_id="end", depends_on=("fast", "slow2")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(
            ordered_task_ids=("start", "fast", "slow1", "slow2", "end"),
            layer_count=4,
        )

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

    def test_duplicate_dependency_entries_deduplicated(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


class TestScalability:
    def test_deep_linear_chain_iterative_no_recursion_error(self) -> None:
        n = 2_000
        tasks = tuple(
            TaskSpec(
                task_id=f"t_{i:04d}",
                depends_on=() if i == 0 else (f"t_{i - 1:04d}",),
            )
            for i in range(n)
        )
        plan = compile_execution_plan(tasks, max_steps=100_000)
        assert len(plan.ordered_task_ids) == n
        assert plan.layer_count == n
        assert plan.ordered_task_ids[0] == "t_0000"
        assert plan.ordered_task_ids[-1] == "t_1999"


class TestErrorPathsAndBounds:
    def test_reject_empty_tasks(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            compile_execution_plan(())

    def test_reject_duplicate_task_id(self) -> None:
        tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
        with pytest.raises(ValueError, match="'a'"):
            compile_execution_plan(tasks)

    def test_reject_unknown_dependency(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
        with pytest.raises(ValueError, match="'missing'"):
            compile_execution_plan(tasks)

    def test_reject_self_loop(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("a",)),)
        with pytest.raises(ValueError, match="'a'"):
            compile_execution_plan(tasks)

    def test_reject_two_node_cycle(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
        )
        with pytest.raises(ValueError, match="cycle"):
            compile_execution_plan(tasks)

    def test_reject_three_node_cycle(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("c",)),
            TaskSpec(task_id="c", depends_on=("a",)),
        )
        with pytest.raises(ValueError, match="cycle"):
            compile_execution_plan(tasks)

    @pytest.mark.parametrize("bad_max_steps", [0, -1, 1_000_001, True, False])
    def test_reject_invalid_max_steps(self, bad_max_steps: int | bool) -> None:
        tasks = (TaskSpec(task_id="a"),)
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=bad_max_steps)

    def test_reject_exceeding_max_steps(self) -> None:
        tasks = tuple(TaskSpec(task_id=f"t{i}") for i in range(10))
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=5)
