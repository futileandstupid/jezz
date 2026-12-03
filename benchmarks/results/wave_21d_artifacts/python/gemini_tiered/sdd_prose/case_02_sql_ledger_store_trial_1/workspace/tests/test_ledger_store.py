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


def test_init_ledger_schema_is_idempotent(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 500)
    init_ledger_schema(conn)
    acct = get_account(conn, "acct-alice")
    assert acct == AccountRecord(account_id="acct-alice", balance_cents=500)


def test_create_and_get_account_positive_and_zero(conn: sqlite3.Connection) -> None:
    alice = create_account(conn, "acct-alice", 10000)
    assert alice == AccountRecord(account_id="acct-alice", balance_cents=10000)
    assert get_account(conn, "acct-alice") == alice

    zero = create_account(conn, "acct-zero", 0)
    assert zero == AccountRecord(account_id="acct-zero", balance_cents=0)
    assert get_account(conn, "acct-zero") == zero


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_account_rejects_empty_or_whitespace_id(
    conn: sqlite3.Connection, bad_id: str
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)


@pytest.mark.parametrize("bad_cents", [-1, -500, 12.5, 10.0, True, False])
def test_create_account_rejects_invalid_initial_cents(
    conn: sqlite3.Connection, bad_cents: Any
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "acct-bad", bad_cents)


def test_create_account_rejects_duplicate_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 500)
    with pytest.raises(ValueError):
        create_account(conn, "acct-alice", 999)
    assert get_account(conn, "acct-alice").balance_cents == 500


@pytest.mark.parametrize("missing_id", ["acct-missing", "", "   "])
def test_get_account_rejects_unknown_or_empty_id(
    conn: sqlite3.Connection, missing_id: str
) -> None:
    with pytest.raises(ValueError):
        get_account(conn, missing_id)


def test_transfer_cents_atomic_conservation(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 250)

    receipt = transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 400)
    assert receipt == TransferReceipt(
        tx_id="tx-001",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )
    alice = get_account(conn, "acct-alice")
    bob = get_account(conn, "acct-bob")
    assert alice.balance_cents == 600
    assert bob.balance_cents == 650
    assert alice.balance_cents + bob.balance_cents == 1250


@pytest.mark.parametrize("bad_amount", [0, -1, -50, 10.5, 1.0, True, False])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection, bad_amount: Any
) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 250)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-bad", "acct-alice", "acct-bob", bad_amount)
    assert get_account(conn, "acct-alice").balance_cents == 1000
    assert get_account(conn, "acct-bob").balance_cents == 250


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 1000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-self", "acct-alice", "acct-alice", 100)
    assert get_account(conn, "acct-alice").balance_cents == 1000


@pytest.mark.parametrize(
    "tx_id,sender_id,recipient_id",
    [
        ("", "acct-alice", "acct-bob"),
        ("   ", "acct-alice", "acct-bob"),
        ("tx-1", "", "acct-bob"),
        ("tx-1", "acct-alice", ""),
        ("tx-1", "  ", "acct-bob"),
        ("tx-1", "acct-alice", "  "),
    ],
)
def test_transfer_cents_rejects_empty_identifiers(
    conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str
) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 250)
    with pytest.raises(ValueError):
        transfer_cents(conn, tx_id, sender_id, recipient_id, 100)
    assert get_account(conn, "acct-alice").balance_cents == 1000
    assert get_account(conn, "acct-bob").balance_cents == 250


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 1000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-no-recip", "acct-alice", "acct-ghost", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-no-sender", "acct-ghost", "acct-alice", 100)
    assert get_account(conn, "acct-alice").balance_cents == 1000


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 250)
    transfer_cents(conn, "tx-dup", "acct-alice", "acct-bob", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-dup", "acct-alice", "acct-bob", 100)
    assert get_account(conn, "acct-alice").balance_cents == 900
    assert get_account(conn, "acct-bob").balance_cents == 350


def test_transfer_cents_rejects_overdraft_without_mutation(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "acct-alice", 300)
    create_account(conn, "acct-bob", 250)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-overdraft", "acct-alice", "acct-bob", 301)
    assert get_account(conn, "acct-alice").balance_cents == 300
    assert get_account(conn, "acct-bob").balance_cents == 250
    row = conn.execute(
        "SELECT 1 FROM transfers WHERE tx_id = ?", ("tx-overdraft",)
    ).fetchone()
    assert row is None


def test_transfer_cents_rolls_back_on_mid_transaction_error(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "acct-alice", 1000)
    create_account(conn, "acct-bob", 250)
    conn.execute(
        """
        CREATE TRIGGER abort_transfer_insert
        BEFORE INSERT ON transfers
        BEGIN
            SELECT RAISE(ABORT, 'simulated mid-transaction failure');
        END;
        """
    )
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-abort", "acct-alice", "acct-bob", 200)
    assert get_account(conn, "acct-alice").balance_cents == 1000
    assert get_account(conn, "acct-bob").balance_cents == 250


def test_sql_injection_strings_treated_as_literal_identifiers(
    conn: sqlite3.Connection,
) -> None:
    payload = "acct'; DROP TABLE accounts; --"
    created = create_account(conn, payload, 100)
    assert created.account_id == payload
    fetched = get_account(conn, payload)
    assert fetched == AccountRecord(account_id=payload, balance_cents=100)
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {"accounts", "transfers"}.issubset(tables)


def test_pydantic_models_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct-1", balance_cents=100, unexpected="x")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=90,
            recipient_balance_cents=110,
            amount_cents=10,
            extra_field=123,  # type: ignore[call-arg]
        )
