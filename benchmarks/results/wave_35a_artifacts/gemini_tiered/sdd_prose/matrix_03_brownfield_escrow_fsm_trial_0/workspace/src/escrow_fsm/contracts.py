"""Domain contracts and immutable models for the deterministic escrow FSM."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Permitted event actions against an escrow ledger."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


def _require_strict_int(value: Any) -> int:
    """Reject booleans, floats, and non-integer inputs before Pydantic coercion."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"Expected an exact integer cent value, got {type(value).__name__}: {value!r}"
        )
    return value


class EscrowEvent(BaseModel):
    """Immutable validated event targeting an escrow ledger."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_cents_strict_int(cls, value: Any) -> int:
        return _require_strict_int(value)


class EscrowLedger(BaseModel):
    """Immutable validated escrow ledger enforcing exact cent conservation."""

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
    def _validate_cent_fields_strict_int(cls, value: Any) -> int:
        return _require_strict_int(value)

    @model_validator(mode="after")
    def _validate_invariants(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Escrow conservation invariant violated: "
                f"held_cents ({self.held_cents}) + released_cents ({self.released_cents}) "
                f"+ refunded_cents ({self.refunded_cents}) != principal_cents ({self.principal_cents})"
            )
        if self.state is EscrowState.CLOSED and self.held_cents != 0:
            raise ValueError(
                f"CLOSED ledger must have held_cents == 0, got {self.held_cents}"
            )
        if self.state is not EscrowState.CLOSED and self.held_cents == 0:
            raise ValueError(
                f"Non-CLOSED ledger in state {self.state!r} must have held_cents > 0"
            )
        return self
