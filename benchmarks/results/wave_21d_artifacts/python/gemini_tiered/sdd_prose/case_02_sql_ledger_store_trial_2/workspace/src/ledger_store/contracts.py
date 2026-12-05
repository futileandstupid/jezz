from pydantic import BaseModel, ConfigDict, Field


class AccountRecord(BaseModel):
    """Immutable snapshot of a ledger account balance in exact integer cents."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)


class TransferReceipt(BaseModel):
    """Result of a committed atomic transfer between two ledger accounts."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)
