from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Immutable-schema representation of a ledger account balance in integer cents."""

    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Receipt returned after an atomic cent transfer between two accounts."""

    model_config = ConfigDict(extra="forbid")
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
