"""Data contracts for the parameterized SQLite ledger store."""

from pydantic import BaseModel

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
)


class AccountRecord(BaseModel):
    """Immutable snapshot of a ledger account and its current balance in cents."""

    model_config = STRICT_FROZEN_CONFIG

    account_id: IdentifierStr
    balance_cents: NonNegativeInt


class TransferReceipt(BaseModel):
    """Immutable receipt returned after an atomic ledger transfer in cents."""

    model_config = STRICT_FROZEN_CONFIG

    tx_id: IdentifierStr
    sender_balance_cents: NonNegativeInt
    recipient_balance_cents: NonNegativeInt
    amount_cents: PositiveInt


__all__ = (
    "AccountRecord",
    "TransferReceipt",
)
