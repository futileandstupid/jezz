from collections.abc import Iterator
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
def conn() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    try:
        yield connection
    finally:
        connection.close()


def _transfer_count(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()
    assert row is not None
    return int(row[0])


def test_init_ledger_schema_is_idempotent() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(connection)
        init_ledger_schema(connection)
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"accounts", "transfers"}.issubset(tables)
    finally:
        connection.close()


def test_contracts_reject_extra_fields_and_non_strict_types() -> None:
    valid_account = AccountRecord(account_id="alice", balance_cents=100)
    assert valid_account.balance_cents == 100

    with pytest.raises(ValidationError):
        AccountRecord.model_validate(
            {"account_id": "alice", "balance_cents": 100, "extra_field": True}
        )

    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "alice", "balance_cents": 100.0})

    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "alice", "balance_cents": True})

    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "t1",
                "sender_balance_cents": 50,
                "recipient_balance_cents": 150,
                "amount_cents": 50,
                "unexpected": 1,
            }
        )

    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "t1",
                "sender_balance_cents": 50,
                "recipient_balance_cents": 150,
                "amount_cents": 50.5,
            }
        )


def test_create_and_get_account_lifecycle(conn: sqlite3.Connection) -> None:
    alice = create_account(conn, "alice", 10000)
    assert alice == AccountRecord(account_id="alice", balance_cents=10000)
    assert get_account(conn, "alice") == alice

    bob = create_account(conn, "bob", 0)
    assert bob == AccountRecord(account_id="bob", balance_cents=0)
    assert get_account(conn, "bob") == bob


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_and_get_account_reject_empty_id(
    conn: sqlite3.Connection, bad_id: str
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 500)
    with pytest.raises(ValueError):
        get_account(conn, bad_id)
    count_row = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()
    assert count_row is not None and count_row[0] == 0


@pytest.mark.parametrize("bad_cents", [-1, -100, 12.5, True, False, "100"])
def test_create_account_rejects_invalid_initial_cents(
    conn: sqlite3.Connection, bad_cents: Any
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "alice", bad_cents)
    with pytest.raises(ValueError):
        get_account(conn, "alice")


def test_create_account_rejects_duplicate_and_preserves_balance(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "alice", 1000)
    with pytest.raises(ValueError):
        create_account(conn, "alice", 2000)
    assert get_account(conn, "alice").balance_cents == 1000


def test_get_account_unknown_raises(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        get_account(conn, "ghost")


def test_transfer_cents_valid_and_conserves_total(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 5000)
    create_account(conn, "bob", 1500)
    create_account(conn, "carol", 0)

    r1 = transfer_cents(conn, "tx-001", "alice", "bob", 1250)
    assert r1 == TransferReceipt(
        tx_id="tx-001",
        sender_balance_cents=3750,
        recipient_balance_cents=2750,
        amount_cents=1250,
    )
    r2 = transfer_cents(conn, "tx-002", "bob", "carol", 750)
    assert r2 == TransferReceipt(
        tx_id="tx-002",
        sender_balance_cents=2000,
        recipient_balance_cents=750,
        amount_cents=750,
    )

    total = (
        get_account(conn, "alice").balance_cents
        + get_account(conn, "bob").balance_cents
        + get_account(conn, "carol").balance_cents
    )
    assert total == 6500
    assert _transfer_count(conn) == 2


def test_transfer_cents_full_balance_drain(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 0)

    receipt = transfer_cents(conn, "tx-drain", "alice", "bob", 1000)
    assert receipt == TransferReceipt(
        tx_id="tx-drain",
        sender_balance_cents=0,
        recipient_balance_cents=1000,
        amount_cents=1000,
    )
    assert get_account(conn, "alice").balance_cents == 0
    assert get_account(conn, "bob").balance_cents == 1000


@pytest.mark.parametrize("bad_amount", [0, -50, 10.5, True, False, "10"])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection, bad_amount: Any
) -> None:
    create_account(conn, "alice", 5000)
    create_account(conn, "bob", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-bad", "alice", "bob", bad_amount)

    assert get_account(conn, "alice").balance_cents == 5000
    assert get_account(conn, "bob").balance_cents == 1000
    assert _transfer_count(conn) == 0


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 5000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-self", "alice", "alice", 100)
    assert get_account(conn, "alice").balance_cents == 5000
    assert _transfer_count(conn) == 0


@pytest.mark.parametrize(
    ("tx_id", "sender", "recipient"),
    [
        ("", "alice", "bob"),
        ("   ", "alice", "bob"),
        ("tx-1", "", "bob"),
        ("tx-2", "alice", "   "),
    ],
)
def test_transfer_cents_rejects_empty_ids(
    conn: sqlite3.Connection, tx_id: str, sender: str, recipient: str
) -> None:
    create_account(conn, "alice", 5000)
    create_account(conn, "bob", 1000)
    with pytest.raises(ValueError):
        transfer_cents(conn, tx_id, sender, recipient, 100)
    assert get_account(conn, "alice").balance_cents == 5000
    assert get_account(conn, "bob").balance_cents == 1000
    assert _transfer_count(conn) == 0


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 5000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-no-recip", "alice", "unknown", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-no-sender", "unknown", "alice", 100)
    assert get_account(conn, "alice").balance_cents == 5000
    assert _transfer_count(conn) == 0


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 5000)
    create_account(conn, "bob", 1000)
    transfer_cents(conn, "tx-dup", "alice", "bob", 500)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-dup", "alice", "bob", 500)

    assert get_account(conn, "alice").balance_cents == 4500
    assert get_account(conn, "bob").balance_cents == 1500
    assert _transfer_count(conn) == 1


def test_transfer_cents_rejects_overdraft(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 1000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-overdraft", "alice", "bob", 501)
    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 1000
    assert _transfer_count(conn) == 0


def test_transfer_cents_rolls_back_on_mid_transfer_failure(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "alice", 5000)
    create_account(conn, "bob", 1000)
    conn.execute(
        """
        CREATE TRIGGER fail_recipient_credit
        BEFORE UPDATE ON accounts
        WHEN NEW.account_id = 'bob'
        BEGIN
            SELECT RAISE(ABORT, 'simulated recipient credit failure');
        END;
        """
    )

    with pytest.raises(sqlite3.DatabaseError, match="simulated recipient credit failure"):
        transfer_cents(conn, "tx-abort", "alice", "bob", 500)

    assert get_account(conn, "alice").balance_cents == 5000
    assert get_account(conn, "bob").balance_cents == 1000
    assert _transfer_count(conn) == 0


def test_sql_injection_payload_stored_literally(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)
    payload = "bob'; DROP TABLE accounts; --"
    created = create_account(conn, payload, 200)
    assert created == AccountRecord(account_id=payload, balance_cents=200)
    assert get_account(conn, payload) == created
    assert get_account(conn, "alice").balance_cents == 1000
