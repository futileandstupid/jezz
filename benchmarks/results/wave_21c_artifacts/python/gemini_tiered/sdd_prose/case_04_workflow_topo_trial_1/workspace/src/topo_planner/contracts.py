from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a task node and its prerequisite task IDs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    """Immutable compiled execution order and exact integer critical-path depth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int
