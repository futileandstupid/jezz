from pydantic import BaseModel, ConfigDict, Field


class AccountRecord(BaseModel):
    """Immutable-style validated representation of a ledger account."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)


class TransferReceipt(BaseModel):
    """Immutable-style validated receipt for a committed cent transfer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)
