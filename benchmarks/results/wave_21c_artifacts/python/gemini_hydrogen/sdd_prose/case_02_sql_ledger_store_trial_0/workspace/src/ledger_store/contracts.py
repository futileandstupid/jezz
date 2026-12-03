"""Strict Pydantic data contracts for the ledger_store package."""

from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Immutable-style snapshot of a ledger account balance in exact integer cents."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Receipt returned after an atomic cent transfer between two distinct accounts."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
