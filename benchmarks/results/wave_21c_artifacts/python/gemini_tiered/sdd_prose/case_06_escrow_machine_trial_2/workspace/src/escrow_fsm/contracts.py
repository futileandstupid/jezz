"""Domain contracts and invariants for the deterministic escrow ledger FSM."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of a single-principal escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported event actions against an escrow ledger."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


def _require_strict_int(value: Any) -> int:
    """Enforce exact integer cent values, rejecting booleans, floats, and strings."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Monetary cent value must be an exact int, got {type(value).__name__}.")
    return value


class EscrowEvent(BaseModel):
    """Immutable command event applied to an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("event_id", mode="before")
    @classmethod
    def _validate_event_id(cls, value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("event_id must be a non-empty, non-whitespace string.")
        return value

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_cents(cls, value: Any) -> int:
        return _require_strict_int(value)


class EscrowLedger(BaseModel):
    """Immutable snapshot of a single-principal escrow ledger."""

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
    def _validate_cent_fields(cls, value: Any) -> int:
        return _require_strict_int(value)

    @model_validator(mode="after")
    def _validate_invariants(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Conservation invariant violated: "
                f"held_cents ({self.held_cents}) + released_cents ({self.released_cents}) "
                f"+ refunded_cents ({self.refunded_cents}) != principal_cents ({self.principal_cents})."
            )
        is_closed = self.state == EscrowState.CLOSED
        is_zero_held = self.held_cents == 0
        if is_closed != is_zero_held:
            raise ValueError(
                "Closure invariant violated: "
                f"state is '{self.state}' while held_cents is {self.held_cents}."
            )
        return self
