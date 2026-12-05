"""Unit tests for the SQLite ledger_store package."""

import sqlite3
from collections.abc import Generator
from typing import Any

import pytest

from ledger_store import (
    AccountRecord,
    TransferReceipt,
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)


@pytest.fixture()
def conn() -> Generator[sqlite3.Connection]:
    """Provide an initialized in-memory SQLite connection."""
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    yield connection
    connection.close()


def test_init_ledger_schema_idempotent() -> None:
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


def test_create_and_get_account(conn: sqlite3.Connection) -> None:
    created = create_account(conn, "acct-1", 1500)
    fetched = get_account(conn, "acct-1")
    expected = AccountRecord(account_id="acct-1", balance_cents=1500)
    assert created == expected
    assert fetched == expected


def test_create_account_zero_balance(conn: sqlite3.Connection) -> None:
    created = create_account(conn, "acct-zero", 0)
    assert created == AccountRecord(account_id="acct-zero", balance_cents=0)


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_account_rejects_empty_id(conn: sqlite3.Connection, bad_id: str) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)


@pytest.mark.parametrize("bad_cents", [-1, -500, 12.5, True, False])
def test_create_account_rejects_invalid_cents(
    conn: sqlite3.Connection,
    bad_cents: Any,
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "acct-bad", bad_cents)


def test_create_account_rejects_duplicate(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-1", 1500)
    with pytest.raises(ValueError):
        create_account(conn, "acct-1", 999)
    assert get_account(conn, "acct-1").balance_cents == 1500


@pytest.mark.parametrize("account_id", ["missing-acct", "", "   "])
def test_get_account_unknown_or_empty(conn: sqlite3.Connection, account_id: str) -> None:
    with pytest.raises(ValueError):
        get_account(conn, account_id)


def test_transfer_cents_valid_and_conserves_cents(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    receipt = transfer_cents(conn, "tx-001", "alice", "bob", 400)
    assert receipt == TransferReceipt(
        tx_id="tx-001",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )
    alice = get_account(conn, "alice")
    bob = get_account(conn, "bob")
    assert alice.balance_cents == 600
    assert bob.balance_cents == 650
    assert alice.balance_cents + bob.balance_cents == 1250


@pytest.mark.parametrize("bad_amount", [0, -10, 1.5, True, False])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection,
    bad_amount: Any,
) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-bad-amt", "alice", "bob", bad_amount)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200


def test_transfer_cents_rejects_empty_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "   ", "alice", "bob", 100)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-self", "alice", "alice", 100)

    assert get_account(conn, "alice").balance_cents == 500


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-no-sender", "charlie", "bob", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-no-recip", "alice", "charlie", 100)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)
    transfer_cents(conn, "tx-001", "alice", "bob", 100)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-001", "alice", "bob", 50)

    assert get_account(conn, "alice").balance_cents == 400
    assert get_account(conn, "bob").balance_cents == 300


def test_transfer_cents_rejects_overdraft(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-overdraft", "alice", "bob", 600)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200
    tx_count = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    assert tx_count == 0
