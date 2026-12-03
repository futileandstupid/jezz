"""Data contracts and enums for the Escrow Finite State Machine."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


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


class EscrowEvent(BaseModel):
    """Immutable event payload applied to an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)


class EscrowLedger(BaseModel):
    """Immutable snapshot of escrow balances, state, and applied event history."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()
