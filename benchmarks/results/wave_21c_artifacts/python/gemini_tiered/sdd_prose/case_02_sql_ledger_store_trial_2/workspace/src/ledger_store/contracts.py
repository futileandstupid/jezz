from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Persisted ledger account state with exact integer cent balance."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Receipt returned after an atomic integer-cent transfer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
