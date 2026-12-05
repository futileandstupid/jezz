"""Data contracts for the SQLite ledger store."""

from pydantic import BaseModel


class AccountRecord(BaseModel):
    """Persisted state of a ledger account in exact integer cents."""

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Receipt returned after an atomic cent transfer between two accounts."""

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
