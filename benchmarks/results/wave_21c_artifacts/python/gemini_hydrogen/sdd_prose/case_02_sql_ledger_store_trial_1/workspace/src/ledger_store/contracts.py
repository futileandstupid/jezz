from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Typed representation of a ledger account and its exact cent balance."""

    model_config = ConfigDict(extra="forbid")

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Typed confirmation of an atomically committed cent transfer."""

    model_config = ConfigDict(extra="forbid")

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
