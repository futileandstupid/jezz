"""Domain contracts and invariants for the escrow finite state machine."""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = 'funded'
    FROZEN = 'frozen'
    CLOSED = 'closed'


class ActionKind(StrEnum):
    """Supported escrow event actions."""

    RELEASE = 'release'
    REFUND = 'refund'
    FREEZE = 'freeze'
    UNFREEZE = 'unfreeze'


class EscrowEvent(BaseModel):
    """Immutable event payload applied to an escrow ledger."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0, strict=True)


class EscrowLedger(BaseModel):
    """Immutable escrow ledger enforcing exact integer-cent conservation."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    principal_cents: int = Field(gt=0, strict=True)
    held_cents: int = Field(ge=0, strict=True)
    released_cents: int = Field(ge=0, strict=True)
    refunded_cents: int = Field(ge=0, strict=True)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode='after')
    def _validate_invariants(self) -> Self:
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                f'Cent conservation violated: held ({self.held_cents}) + '
                f'released ({self.released_cents}) + refunded ({self.refunded_cents}) '
                f'!= principal ({self.principal_cents})'
            )
        if self.state is EscrowState.CLOSED and self.held_cents != 0:
            raise ValueError(
                f'CLOSED ledger must have held_cents == 0, got {self.held_cents}'
            )
        if self.state is not EscrowState.CLOSED and self.held_cents == 0:
            raise ValueError(
                f'Non-CLOSED ledger ({self.state.value}) must have held_cents > 0'
            )
        return self
