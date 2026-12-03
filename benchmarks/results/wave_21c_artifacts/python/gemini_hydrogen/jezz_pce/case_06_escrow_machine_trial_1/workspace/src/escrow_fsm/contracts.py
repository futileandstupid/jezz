from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
)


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
    """Immutable event requesting an escrow state transition."""

    model_config = STRICT_FROZEN_CONFIG

    event_id: IdentifierStr
    action: ActionKind
    amount_cents: NonNegativeInt = 0


class EscrowLedger(BaseModel):
    """Immutable snapshot of an escrow account conserving principal."""

    model_config = STRICT_FROZEN_CONFIG

    principal_cents: PositiveInt
    held_cents: NonNegativeInt
    released_cents: NonNegativeInt
    refunded_cents: NonNegativeInt
    state: EscrowState
    applied_event_ids: Annotated[
        tuple[IdentifierStr, ...],
        Field(max_length=10_000),
    ] = ()

    @model_validator(mode="after")
    def _validate_invariants(self) -> Self:
        """Enforce principal conservation and closed-state zero-balance invariants."""
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Principal conservation violated: {total} != {self.principal_cents}"
            )
        if (self.state == EscrowState.CLOSED) != (self.held_cents == 0):
            raise ValueError(
                "EscrowState.CLOSED must hold if and only if held_cents == 0"
            )
        return self
