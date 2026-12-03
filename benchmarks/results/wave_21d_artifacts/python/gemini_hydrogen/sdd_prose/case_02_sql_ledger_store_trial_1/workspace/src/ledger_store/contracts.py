from pydantic import BaseModel, ConfigDict, StrictInt


class AccountRecord(BaseModel):
    """Represents a ledger account and its exact cent balance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    account_id: str
    balance_cents: StrictInt


class TransferReceipt(BaseModel):
    """Receipt returned after a successful atomic cent transfer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tx_id: str
    sender_balance_cents: StrictInt
    recipient_balance_cents: StrictInt
    amount_cents: StrictInt
