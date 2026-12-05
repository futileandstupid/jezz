from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator


def _require_exact_int(value: Any) -> int:
    """Ensure monetary cent values are exact Python integers, not bool or float."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Monetary cent values must be exact integers (not bool or float)")
    return value


class AccountRecord(BaseModel):
    """Immutable ledger account snapshot with exact integer cent balance."""

    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int

    @field_validator("balance_cents", mode="before")
    @classmethod
    def _validate_balance_cents(cls, value: Any) -> int:
        return _require_exact_int(value)


class TransferReceipt(BaseModel):
    """Atomic transfer receipt with exact post-transfer integer cent balances."""

    model_config = ConfigDict(extra="forbid")
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int

    @field_validator(
        "sender_balance_cents",
        "recipient_balance_cents",
        "amount_cents",
        mode="before",
    )
    @classmethod
    def _validate_cent_fields(cls, value: Any) -> int:
        return _require_exact_int(value)
