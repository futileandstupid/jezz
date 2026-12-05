from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Immutable-contract representation of a ledger account."""

    model_config = ConfigDict(extra="forbid")

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Immutable-contract receipt returned after an atomic cent transfer."""

    model_config = ConfigDict(extra="forbid")

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
