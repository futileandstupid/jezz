import sqlite3
from typing import Any

from pydantic import ValidationError
import pytest

from ledger_store import (
    AccountRecord,
    TransferReceipt,
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)


@pytest.fixture
def ledger_conn() -> sqlite3.Connection:
    """Provide an initialized in-memory SQLite ledger connection."""
    conn = sqlite3.connect(":memory:")
    init_ledger_schema(conn)
    return conn


def test_init_ledger_schema_idempotent_preserves_data(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "alice", 500)
    init_ledger_schema(ledger_conn)
    init_ledger_schema(ledger_conn)

    alice = get_account(ledger_conn, "alice")
    assert alice == AccountRecord(account_id="alice", balance_cents=500)


def test_create_and_get_account_zero_and_positive(ledger_conn: sqlite3.Connection) -> None:
    zero_acc = create_account(ledger_conn, "zero", 0)
    alice_acc = create_account(ledger_conn, "alice", 1000)

    assert zero_acc == AccountRecord(account_id="zero", balance_cents=0)
    assert alice_acc == AccountRecord(account_id="alice", balance_cents=1000)
    assert get_account(ledger_conn, "zero") == zero_acc
    assert get_account(ledger_conn, "alice") == alice_acc


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_and_get_account_rejects_empty_ids(
    ledger_conn: sqlite3.Connection,
    bad_id: str,
) -> None:
    with pytest.raises(ValueError):
        create_account(ledger_conn, bad_id, 100)
    with pytest.raises(ValueError):
        get_account(ledger_conn, bad_id)


@pytest.mark.parametrize("bad_cents", [-1, -500, True, False, 10.5, 10.0])
def test_create_account_rejects_invalid_cents(
    ledger_conn: sqlite3.Connection,
    bad_cents: Any,
) -> None:
    with pytest.raises(ValueError):
        create_account(ledger_conn, "alice", bad_cents)


def test_create_account_rejects_duplicate_without_mutation(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "alice", 1000)
    with pytest.raises(ValueError):
        create_account(ledger_conn, "alice", 200)
    assert get_account(ledger_conn, "alice").balance_cents == 1000


def test_get_account_unknown_raises(ledger_conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        get_account(ledger_conn, "nonexistent")


def test_transfer_cents_atomic_and_conserves_total(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "alice", 1000)
    create_account(ledger_conn, "bob", 250)

    receipt = transfer_cents(ledger_conn, "tx-1", "alice", "bob", 400)
    assert receipt == TransferReceipt(
        tx_id="tx-1",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )

    alice = get_account(ledger_conn, "alice")
    bob = get_account(ledger_conn, "bob")
    assert alice.balance_cents == 600
    assert bob.balance_cents == 650
    assert alice.balance_cents + bob.balance_cents == 1250


@pytest.mark.parametrize("bad_amount", [0, -1, -100, True, False, 12.5, 10.0])
def test_transfer_cents_rejects_invalid_amounts(
    ledger_conn: sqlite3.Connection,
    bad_amount: Any,
) -> None:
    create_account(ledger_conn, "alice", 1000)
    create_account(ledger_conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, "tx-bad", "alice", "bob", bad_amount)

    assert get_account(ledger_conn, "alice").balance_cents == 1000
    assert get_account(ledger_conn, "bob").balance_cents == 250


def test_transfer_cents_rejects_self_transfer(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "alice", 1000)
    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, "tx-self", "alice", "alice", 100)
    assert get_account(ledger_conn, "alice").balance_cents == 1000


def test_transfer_cents_rejects_unknown_accounts_no_mutation(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "alice", 1000)
    create_account(ledger_conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, "tx-no-sender", "ghost", "bob", 100)
    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, "tx-no-recipient", "alice", "ghost", 100)

    assert get_account(ledger_conn, "alice").balance_cents == 1000
    assert get_account(ledger_conn, "bob").balance_cents == 250


def test_transfer_cents_rejects_overdraft_and_duplicate_tx_id(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "alice", 1000)
    create_account(ledger_conn, "bob", 250)

    transfer_cents(ledger_conn, "tx-1", "alice", "bob", 400)

    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, "tx-overdraft", "alice", "bob", 601)
    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, "tx-1", "alice", "bob", 100)

    assert get_account(ledger_conn, "alice").balance_cents == 600
    assert get_account(ledger_conn, "bob").balance_cents == 650


def test_contracts_forbid_extra_fields_and_enforce_strict_types() -> None:
    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "alice", "balance_cents": 100, "extra": 1})
    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "tx-1",
                "sender_balance_cents": 600,
                "recipient_balance_cents": 650,
                "amount_cents": 400,
                "unexpected": "bad",
            }
        )
    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "alice", "balance_cents": True})
    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "tx-1",
                "sender_balance_cents": 600,
                "recipient_balance_cents": 650,
                "amount_cents": 10.0,
            }
        )
