from __future__ import annotations

from pydantic import BaseModel, ConfigDict, StrictInt, field_validator


def _reject_empty_str(value: str, field_name: str) -> str:
    """Ensure identifier strings are non-empty and not whitespace-only."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


class AccountRecord(BaseModel):
    """Typed representation of a persisted ledger account."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str
    balance_cents: StrictInt

    @field_validator("account_id")
    @classmethod
    def _validate_account_id(cls, value: str) -> str:
        return _reject_empty_str(value, "account_id")

    @field_validator("balance_cents")
    @classmethod
    def _validate_balance_cents(cls, value: int) -> int:
        if value < 0:
            raise ValueError("balance_cents must be >= 0")
        return value


class TransferReceipt(BaseModel):
    """Typed receipt returned after an atomic cent transfer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str
    sender_balance_cents: StrictInt
    recipient_balance_cents: StrictInt
    amount_cents: StrictInt

    @field_validator("tx_id")
    @classmethod
    def _validate_tx_id(cls, value: str) -> str:
        return _reject_empty_str(value, "tx_id")

    @field_validator("sender_balance_cents", "recipient_balance_cents")
    @classmethod
    def _validate_balances(cls, value: int) -> int:
        if value < 0:
            raise ValueError("account balance_cents must be >= 0")
        return value

    @field_validator("amount_cents")
    @classmethod
    def _validate_amount_cents(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("amount_cents must be > 0")
        return value
