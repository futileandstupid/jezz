"""Domain enums and validated immutable data contracts for escrow_fsm."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported event actions on an escrow ledger."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


def _validate_exact_int(value: Any) -> int:
    """Reject booleans, floats, and non-integers to preserve exact integer cent arithmetic."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Monetary cent value must be an exact int, got {type(value).__name__}.")
    return value


class EscrowEvent(BaseModel):
    """Immutable event payload targeting an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _check_amount_exact_int(cls, value: Any) -> int:
        return _validate_exact_int(value)


class EscrowLedger(BaseModel):
    """Immutable escrow ledger enforcing exact cent conservation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @field_validator(
        "principal_cents",
        "held_cents",
        "released_cents",
        "refunded_cents",
        mode="before",
    )
    @classmethod
    def _check_cent_fields_exact_int(cls, value: Any) -> int:
        return _validate_exact_int(value)

    @model_validator(mode="after")
    def _validate_conservation(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Conservation invariant violated: "
                f"held_cents ({self.held_cents}) + released_cents ({self.released_cents}) + "
                f"refunded_cents ({self.refunded_cents}) = {total_cents} "
                f"!= principal_cents ({self.principal_cents})."
            )
        return self
