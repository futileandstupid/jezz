from pydantic import BaseModel

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
)


class AccountRecord(BaseModel):
    """Immutable ledger account state with non-negative cent balance."""

    model_config = STRICT_FROZEN_CONFIG

    account_id: IdentifierStr
    balance_cents: NonNegativeInt


class TransferReceipt(BaseModel):
    """Immutable receipt of an atomic cent transfer between two accounts."""

    model_config = STRICT_FROZEN_CONFIG

    tx_id: IdentifierStr
    sender_balance_cents: NonNegativeInt
    recipient_balance_cents: NonNegativeInt
    amount_cents: PositiveInt
