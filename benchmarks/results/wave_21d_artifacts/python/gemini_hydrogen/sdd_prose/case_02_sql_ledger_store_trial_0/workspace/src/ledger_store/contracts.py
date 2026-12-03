from pydantic import BaseModel, ConfigDict, Field


class AccountRecord(BaseModel):
    """Immutable snapshot of a ledger account balance in integer cents."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)


class TransferReceipt(BaseModel):
    """Receipt returned upon successful atomic cent transfer."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)
