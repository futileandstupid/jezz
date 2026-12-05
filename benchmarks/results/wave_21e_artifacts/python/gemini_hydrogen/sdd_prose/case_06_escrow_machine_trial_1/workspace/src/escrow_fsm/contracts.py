from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EscrowState(StrEnum):
    """Lifecycle states for an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported event actions in the escrow FSM."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


def _reject_non_integer_numeric(value: object) -> object:
    """Reject bool and float values so monetary cents remain exact integers."""
    if isinstance(value, (bool, float)):
        raise ValueError("Monetary cent amounts must be exact integers, not bool or float")
    return value


class EscrowEvent(BaseModel):
    """Immutable event applied to an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_cents(cls, value: object) -> object:
        return _reject_non_integer_numeric(value)


class EscrowLedger(BaseModel):
    """Immutable escrow ledger state with strict cent-conservation validation."""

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
    def _validate_cent_fields(cls, value: object) -> object:
        return _reject_non_integer_numeric(value)

    @model_validator(mode="after")
    def _validate_cent_conservation(self) -> Self:
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Cent conservation violated: held ({self.held_cents}) + "
                f"released ({self.released_cents}) + refunded ({self.refunded_cents}) "
                f"= {total} != principal ({self.principal_cents})"
            )
        return self
