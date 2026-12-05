"""Domain contracts, enums, and invariant-enforcing models for escrow_fsm."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported escrow state-transition actions."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


def _validate_strict_int(value: object) -> int:
    """Ensure monetary cent values are exact integers, rejecting booleans, floats, and strings."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Monetary cent fields must be exact integers, not bool or float")
    return value


class EscrowEvent(BaseModel):
    """Immutable command event applied to an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("event_id", mode="before")
    @classmethod
    def _validate_event_id(cls, value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("event_id must be a non-empty string")
        return value

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_cents(cls, value: object) -> int:
        return _validate_strict_int(value)


class EscrowLedger(BaseModel):
    """Immutable escrow ledger enforcing cent conservation and state consistency."""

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
    def _validate_cent_fields(cls, value: object) -> int:
        return _validate_strict_int(value)

    @model_validator(mode="after")
    def _validate_ledger_invariants(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Cent conservation violated: "
                f"held ({self.held_cents}) + released ({self.released_cents}) "
                f"+ refunded ({self.refunded_cents}) != principal ({self.principal_cents})"
            )
        if self.state == EscrowState.CLOSED and self.held_cents != 0:
            raise ValueError("CLOSED escrow must have held_cents == 0")
        if self.state != EscrowState.CLOSED and self.held_cents == 0:
            raise ValueError("Escrow with held_cents == 0 must be in CLOSED state")
        return self
