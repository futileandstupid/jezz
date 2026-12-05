import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContracts:
    def test_task_spec_immutability_and_extra_forbid(self) -> None:
        spec = TaskSpec(task_id="a", depends_on=("b",))
        with pytest.raises(ValidationError):
            spec.task_id = "x"  # type: ignore[misc]

        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", unexpected="nope")  # type: ignore[call-arg]

    def test_task_spec_field_length_constraints(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a" * 129)
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", depends_on=tuple(f"d{i}" for i in range(129)))

        valid = TaskSpec(task_id="a" * 128, depends_on=tuple(f"d{i}" for i in range(128)))
        assert len(valid.task_id) == 128
        assert len(valid.depends_on) == 128

    def test_execution_plan_immutability_and_constraints(self) -> None:
        plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
        with pytest.raises(ValidationError):
            plan.layer_count = 2  # type: ignore[misc]

        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=0)

        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra_field=1)  # type: ignore[call-arg]


class TestInputGuardrails:
    def test_empty_tasks_rejected(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            compile_execution_plan(())

    @pytest.mark.parametrize("bad_steps", [-1, 0, 1_000_001])
    def test_invalid_max_steps_rejected(self, bad_steps: int) -> None:
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan((TaskSpec(task_id="a"),), max_steps=bad_steps)

    @pytest.mark.parametrize("good_steps", [1, 1_000_000])
    def test_valid_boundary_max_steps_accepted(self, good_steps: int) -> None:
        plan = compile_execution_plan((TaskSpec(task_id="a"),), max_steps=good_steps)
        assert plan == ExecutionPlan(ordered_task_ids=("a",), layer_count=1)


class TestGraphIntegrity:
    def test_duplicate_task_id_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))
        with pytest.raises(ValueError, match="Duplicate task_id"):
            compile_execution_plan(tasks)

    def test_unknown_depends_on_rejected(self) -> None:
        tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)
        with pytest.raises(ValueError, match="missing"):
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

    def test_three_node_cycle_with_root_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="root"),
            TaskSpec(task_id="a", depends_on=("root", "c")),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("b",)),
        )
        with pytest.raises(ValueError, match="Cycle"):
            compile_execution_plan(tasks)


class TestOrderingAndDepth:
    def test_single_independent_task(self) -> None:
        plan = compile_execution_plan((TaskSpec(task_id="solo"),))
        assert plan == ExecutionPlan(ordered_task_ids=("solo",), layer_count=1)

    def test_independent_tasks_lexicographical_order(self) -> None:
        tasks = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)

    def test_diamond_dag(self) -> None:
        tasks = (
            TaskSpec(task_id="d", depends_on=("b", "c")),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="a"),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("a", "b", "c", "d")
        assert plan.layer_count == 3

    def test_duplicate_depends_on_deduplicated(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a", "a")),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)


class TestBoundedAndIterativeExecution:
    def test_max_steps_exceeded_raises_value_error(self) -> None:
        tasks = (
            TaskSpec(task_id="t1"),
            TaskSpec(task_id="t2", depends_on=("t1",)),
            TaskSpec(task_id="t3", depends_on=("t2",)),
            TaskSpec(task_id="t4", depends_on=("t3",)),
            TaskSpec(task_id="t5", depends_on=("t4",)),
        )
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=3)

    def test_deep_chain_iterative_no_recursion_error(self) -> None:
        tasks_list = [TaskSpec(task_id="t0000")]
        for i in range(1, 1500):
            tasks_list.append(TaskSpec(task_id=f"t{i:04d}", depends_on=(f"t{i - 1:04d}",)))
        tasks = tuple(tasks_list)

        plan = compile_execution_plan(tasks, max_steps=10_000)
        assert len(plan.ordered_task_ids) == 1500
        assert plan.ordered_task_ids[0] == "t0000"
        assert plan.ordered_task_ids[-1] == "t1499"
        assert plan.layer_count == 1500
