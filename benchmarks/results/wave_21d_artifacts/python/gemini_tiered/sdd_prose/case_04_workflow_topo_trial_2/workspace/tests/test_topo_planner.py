from itertools import permutations

import pytest
from pydantic import ValidationError

from topo_planner import ExecutionPlan, TaskSpec, compile_execution_plan


class TestContracts:
    def test_task_spec_valid_boundaries(self) -> None:
        min_task = TaskSpec(task_id="a", depends_on=())
        assert min_task.task_id == "a"
        assert min_task.depends_on == ()

        max_id = "x" * 128
        max_deps = tuple(f"dep_{i}" for i in range(128))
        max_task = TaskSpec(task_id=max_id, depends_on=max_deps)
        assert max_task.task_id == max_id
        assert len(max_task.depends_on) == 128

    def test_task_spec_rejects_invalid_task_id(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="")
        with pytest.raises(ValidationError):
            TaskSpec(task_id="x" * 129)

    def test_task_spec_rejects_too_many_depends_on(self) -> None:
        too_many_deps = tuple(str(i) for i in range(129))
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", depends_on=too_many_deps)

    def test_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            TaskSpec(task_id="a", foo="bar")  # type: ignore[call-arg]
        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=1, extra=123)  # type: ignore[call-arg]

    def test_execution_plan_layer_count_constraints(self) -> None:
        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=0)
        with pytest.raises(ValidationError):
            ExecutionPlan(ordered_task_ids=("a",), layer_count=-1)

    def test_models_are_frozen(self) -> None:
        task = TaskSpec(task_id="a")
        plan = ExecutionPlan(ordered_task_ids=("a",), layer_count=1)
        with pytest.raises(ValidationError):
            task.task_id = "b"  # type: ignore[misc]
        with pytest.raises(ValidationError):
            plan.layer_count = 2  # type: ignore[misc]


class TestSchedulingAndCriticalPath:
    def test_independent_tasks_lexicographical_order_and_layer_one(self) -> None:
        tasks = (
            TaskSpec(task_id="c"),
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b"),
        )
        plan = compile_execution_plan(tasks)
        assert plan == ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)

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

    def test_asymmetric_branches_global_lexicographical_tie_break(self) -> None:
        tasks = (
            TaskSpec(task_id="z"),
            TaskSpec(task_id="a", depends_on=("z",)),
            TaskSpec(task_id="b"),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("b", "z", "a")
        assert plan.layer_count == 2

    def test_longer_chain_determines_critical_path_layer_count(self) -> None:
        tasks = (
            TaskSpec(task_id="t1"),
            TaskSpec(task_id="t2", depends_on=("t1",)),
            TaskSpec(task_id="t3", depends_on=("t2",)),
            TaskSpec(task_id="t4", depends_on=("t1", "t3")),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("t1", "t2", "t3", "t4")
        assert plan.layer_count == 4

    def test_duplicate_dependencies_within_single_task_are_deduplicated(self) -> None:
        tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a", "a")),
        )
        plan = compile_execution_plan(tasks)
        assert plan.ordered_task_ids == ("a", "b")
        assert plan.layer_count == 2

    def test_input_permutation_invariance(self) -> None:
        base_tasks = (
            TaskSpec(task_id="a"),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c", depends_on=("a",)),
            TaskSpec(task_id="d", depends_on=("b", "c")),
        )
        expected = compile_execution_plan(base_tasks)
        for perm in permutations(base_tasks):
            assert compile_execution_plan(perm) == expected


class TestDefensiveValidation:
    def test_empty_tasks_rejected(self) -> None:
        with pytest.raises(ValueError, match="at least one"):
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

    def test_multi_node_cycle_with_acyclic_component_rejected(self) -> None:
        tasks = (
            TaskSpec(task_id="a", depends_on=("b",)),
            TaskSpec(task_id="b", depends_on=("a",)),
            TaskSpec(task_id="c"),
        )
        with pytest.raises(ValueError, match="cycle"):
            compile_execution_plan(tasks)

    @pytest.mark.parametrize(
        "bad_max_steps",
        [0, -5, 1_000_001, True, False, 1.5, "10"],
    )
    def test_invalid_max_steps_rejected(self, bad_max_steps: object) -> None:
        tasks = (TaskSpec(task_id="a"),)
        with pytest.raises(ValueError, match="max_steps"):
            compile_execution_plan(tasks, max_steps=bad_max_steps)  # type: ignore[arg-type]

    def test_step_budget_exhaustion_rejected(self) -> None:
        tasks = tuple(
            TaskSpec(task_id=f"t{i}", depends_on=() if i == 0 else (f"t{i - 1}",))
            for i in range(10)
        )
        with pytest.raises(ValueError, match="step budget exceeded"):
            compile_execution_plan(tasks, max_steps=3)


class TestScalability:
    def test_deep_linear_chain_executes_iteratively(self) -> None:
        tasks = tuple(
            TaskSpec(
                task_id=f"t{i:04d}",
                depends_on=() if i == 0 else (f"t{i - 1:04d}",),
            )
            for i in range(2500)
        )
        plan = compile_execution_plan(tasks, max_steps=100_000)
        assert plan.layer_count == 2500
        assert len(plan.ordered_task_ids) == 2500
        assert plan.ordered_task_ids[0] == "t0000"
        assert plan.ordered_task_ids[-1] == "t2499"
