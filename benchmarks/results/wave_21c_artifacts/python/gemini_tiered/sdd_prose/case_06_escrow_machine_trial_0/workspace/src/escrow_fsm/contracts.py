"""Domain contracts and validated immutable models for the escrow FSM."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _require_exact_int(value: Any) -> int:
    """Reject booleans, floats, and non-integer types before Pydantic coercion."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Expected exact int, got {type(value).__name__}")
    return value


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported escrow transition actions."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Immutable event command targeting an escrow ledger."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_exact_int(cls, value: Any) -> int:
        return _require_exact_int(value)


class EscrowLedger(BaseModel):
    """Immutable escrow ledger state with strict integer-cent conservation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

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
    def _validate_cents_exact_int(cls, value: Any) -> int:
        return _require_exact_int(value)

    @model_validator(mode="after")
    def _validate_cent_conservation(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Cent conservation violated: "
                f"held({self.held_cents}) + released({self.released_cents}) "
                f"+ refunded({self.refunded_cents}) = {total_cents} "
                f"!= principal({self.principal_cents})"
            )
        return self
