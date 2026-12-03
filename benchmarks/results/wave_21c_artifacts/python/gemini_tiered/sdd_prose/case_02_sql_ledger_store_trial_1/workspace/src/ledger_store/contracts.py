"""Strict Pydantic data contracts for the SQLite ledger store."""

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _require_non_blank(value: str) -> str:
    """Ensure identifier strings contain non-whitespace characters."""
    if not value.strip():
        raise ValueError("Identifier must not be empty or whitespace-only")
    return value


class AccountRecord(BaseModel):
    """Validated snapshot of a ledger account balance in exact integer cents."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)

    @field_validator("account_id")
    @classmethod
    def _validate_account_id(cls, value: str) -> str:
        return _require_non_blank(value)


class TransferReceipt(BaseModel):
    """Validated receipt returned upon committing an atomic cent transfer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)

    @field_validator("tx_id")
    @classmethod
    def _validate_tx_id(cls, value: str) -> str:
        return _require_non_blank(value)
