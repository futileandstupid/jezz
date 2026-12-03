"""Pydantic v2 data contracts for the ledger_store package."""

from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Persisted ledger account snapshot with exact integer cent balance."""

    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Result of a committed atomic transfer between two ledger accounts."""

    model_config = ConfigDict(extra="forbid")
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
