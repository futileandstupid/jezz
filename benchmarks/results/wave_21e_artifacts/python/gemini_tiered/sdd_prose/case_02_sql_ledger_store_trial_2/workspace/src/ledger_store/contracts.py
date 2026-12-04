from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Validated account balance record in exact integer cents."""

    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Validated receipt returned after an atomic cent transfer."""

    model_config = ConfigDict(extra="forbid")
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
