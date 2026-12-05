"""Pydantic data contracts for the topological execution planner."""

from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Specification for a single task node in a dependency DAG."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    """Compiled deterministic execution plan for a task DAG."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
