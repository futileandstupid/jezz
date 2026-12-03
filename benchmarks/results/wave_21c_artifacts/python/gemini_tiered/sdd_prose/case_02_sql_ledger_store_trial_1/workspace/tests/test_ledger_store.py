"""Unit and integration tests for ledger_store."""

import sqlite3
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import ValidationError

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
    """Provide a fresh, initialized in-memory SQLite connection per test."""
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
        create_account(connection, "acct-alice", 1000)
        init_ledger_schema(connection)

        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"accounts", "transfers"}.issubset(tables)
        assert get_account(connection, "acct-alice") == AccountRecord(
            account_id="acct-alice",
            balance_cents=1000,
        )
    finally:
        connection.close()


def test_create_and_get_account_positive_and_zero_cents(conn: sqlite3.Connection) -> None:
    alice = create_account(conn, "acct-alice", 10000)
    zero = create_account(conn, "acct-zero", 0)

    assert alice == AccountRecord(account_id="acct-alice", balance_cents=10000)
    assert zero == AccountRecord(account_id="acct-zero", balance_cents=0)
    assert get_account(conn, "acct-alice") == alice
    assert get_account(conn, "acct-zero") == zero


@pytest.mark.parametrize(
    ("account_id", "initial_cents"),
    [
        ("", 100),
        ("   ", 100),
        ("acct-neg", -1),
        ("acct-float", 10.5),
        ("acct-bool-true", True),
        ("acct-bool-false", False),
    ],
)
def test_create_account_rejects_invalid_inputs(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: Any,
) -> None:
    create_account(conn, "acct-alice", 5000)
    with pytest.raises(ValueError):
        create_account(conn, account_id, initial_cents)
    assert get_account(conn, "acct-alice").balance_cents == 5000


def test_create_account_rejects_duplicate_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 5000)
    with pytest.raises(ValueError, match="already exists"):
        create_account(conn, "acct-alice", 9999)
    assert get_account(conn, "acct-alice").balance_cents == 5000


@pytest.mark.parametrize("account_id", ["acct-missing", "", "   "])
def test_get_account_rejects_unknown_or_empty(conn: sqlite3.Connection, account_id: str) -> None:
    with pytest.raises(ValueError):
        get_account(conn, account_id)


def test_transfer_cents_normal_flow_and_conservation(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 10000)
    create_account(conn, "acct-bob", 2500)

    receipt = transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 3750)

    assert receipt == TransferReceipt(
        tx_id="tx-001",
        sender_balance_cents=6250,
        recipient_balance_cents=6250,
        amount_cents=3750,
    )
    alice = get_account(conn, "acct-alice")
    bob = get_account(conn, "acct-bob")
    assert alice.balance_cents == 6250
    assert bob.balance_cents == 6250
    assert alice.balance_cents + bob.balance_cents == 12500
    assert _transfer_count(conn) == 1


def test_transfer_entire_balance_to_zero(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 500)
    create_account(conn, "acct-bob", 100)

    receipt = transfer_cents(conn, "tx-all", "acct-alice", "acct-bob", 500)
    assert receipt == TransferReceipt(
        tx_id="tx-all",
        sender_balance_cents=0,
        recipient_balance_cents=600,
        amount_cents=500,
    )
    assert get_account(conn, "acct-alice").balance_cents == 0
    assert get_account(conn, "acct-bob").balance_cents == 600


@pytest.mark.parametrize(
    ("tx_id", "sender_id", "recipient_id", "amount_cents"),
    [
        ("", "acct-alice", "acct-bob", 100),
        ("   ", "acct-alice", "acct-bob", 100),
        ("tx-zero", "acct-alice", "acct-bob", 0),
        ("tx-neg", "acct-alice", "acct-bob", -50),
        ("tx-float", "acct-alice", "acct-bob", 10.0),
        ("tx-bool", "acct-alice", "acct-bob", True),
        ("tx-self", "acct-alice", "acct-alice", 100),
        ("tx-missing-recip", "acct-alice", "acct-ghost", 100),
        ("tx-missing-sender", "acct-ghost", "acct-bob", 100),
    ],
)
def test_transfer_cents_rejects_invalid_requests_without_mutation(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: Any,
) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 500)

    with pytest.raises(ValueError):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)

    assert get_account(conn, "acct-alice").balance_cents == 1000
    assert get_account(conn, "acct-bob").balance_cents == 500
    assert _transfer_count(conn) == 0


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 500)
    transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 200)

    with pytest.raises(ValueError, match="Duplicate transaction id"):
        transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 200)

    assert get_account(conn, "acct-alice").balance_cents == 800
    assert get_account(conn, "acct-bob").balance_cents == 700
    assert _transfer_count(conn) == 1


def test_transfer_cents_rejects_overdraft_without_mutation(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 300)
    create_account(conn, "acct-bob", 500)

    with pytest.raises(ValueError, match="Insufficient funds"):
        transfer_cents(conn, "tx-overdraft", "acct-alice", "acct-bob", 301)

    assert get_account(conn, "acct-alice").balance_cents == 300
    assert get_account(conn, "acct-bob").balance_cents == 500
    assert _transfer_count(conn) == 0


def test_transfer_cents_rolls_back_on_mid_transfer_sqlite_error(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 500)
    conn.execute(
        """
        CREATE TRIGGER fail_bob_credit
        BEFORE UPDATE ON accounts
        WHEN NEW.account_id = 'acct-bob'
        BEGIN
            SELECT RAISE(ABORT, 'simulated credit failure');
        END;
        """
    )
    conn.commit()

    with pytest.raises(sqlite3.DatabaseError, match="simulated credit failure"):
        transfer_cents(conn, "tx-fail", "acct-alice", "acct-bob", 250)

    assert get_account(conn, "acct-alice").balance_cents == 1000
    assert get_account(conn, "acct-bob").balance_cents == 500
    assert _transfer_count(conn) == 0


def test_sql_injection_payload_is_handled_safely(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 1000)
    payload = "evil'; DROP TABLE accounts; --"

    created = create_account(conn, payload, 500)
    fetched = get_account(conn, payload)

    assert created == AccountRecord(account_id=payload, balance_cents=500)
    assert fetched == created
    assert get_account(conn, "acct-alice").balance_cents == 1000


def test_contracts_enforce_strict_types_and_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct-1", balance_cents=100, unexpected="x")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct-1", balance_cents=10.5)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct-1", balance_cents=True)

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=100,
            recipient_balance_cents=200,
            amount_cents=50,
            extra_field=1,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=100.0,  # type: ignore[arg-type]
            recipient_balance_cents=200,
            amount_cents=50,
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=100,
            recipient_balance_cents=200,
            amount_cents=True,
        )
