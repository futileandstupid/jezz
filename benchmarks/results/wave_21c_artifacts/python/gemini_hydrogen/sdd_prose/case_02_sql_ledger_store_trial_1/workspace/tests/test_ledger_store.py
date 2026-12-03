import sqlite3
from typing import Generator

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
def conn() -> Generator[sqlite3.Connection, None, None]:
    """Provide an isolated, initialized in-memory SQLite connection."""
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    init_ledger_schema(connection)
    yield connection
    connection.close()


def test_init_ledger_schema_idempotent(conn: sqlite3.Connection) -> None:
    """Repeated init_ledger_schema calls succeed without error and preserve tables."""
    init_ledger_schema(conn)
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "accounts" in tables
    assert "ledger_transactions" in tables


def test_contracts_forbid_extra_fields() -> None:
    """Pydantic contracts reject unexpected extra fields."""
    with pytest.raises(ValidationError):
        AccountRecord(account_id="alice", balance_cents=100, extra_field="bad")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=50,
            recipient_balance_cents=150,
            amount_cents=50,
            unexpected=1,  # type: ignore[call-arg]
        )


def test_create_and_get_account(conn: sqlite3.Connection) -> None:
    """Accounts can be created with >= 0 cents and retrieved accurately."""
    created_alice = create_account(conn, "alice", 5000)
    assert created_alice == AccountRecord(account_id="alice", balance_cents=5000)
    assert get_account(conn, "alice") == AccountRecord(account_id="alice", balance_cents=5000)

    created_zero = create_account(conn, "zero", 0)
    assert created_zero == AccountRecord(account_id="zero", balance_cents=0)
    assert get_account(conn, "zero") == AccountRecord(account_id="zero", balance_cents=0)


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_account_rejects_empty_or_whitespace_id(
    conn: sqlite3.Connection,
    bad_id: str,
) -> None:
    """Empty or whitespace-only account IDs raise ValueError without mutation."""
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)
    assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0


@pytest.mark.parametrize("bad_cents", [-1, -100, True, False, 12.5])
def test_create_account_rejects_invalid_initial_cents(
    conn: sqlite3.Connection,
    bad_cents: object,
) -> None:
    """Negative, bool, or float initial_cents raise ValueError without mutation."""
    with pytest.raises(ValueError):
        create_account(conn, "alice", bad_cents)  # type: ignore[arg-type]
    assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0


def test_create_account_rejects_duplicate_id(conn: sqlite3.Connection) -> None:
    """Duplicate account_id raises ValueError without altering existing balance."""
    create_account(conn, "alice", 5000)
    with pytest.raises(ValueError):
        create_account(conn, "alice", 9999)
    assert get_account(conn, "alice") == AccountRecord(account_id="alice", balance_cents=5000)


@pytest.mark.parametrize("bad_id", ["nonexistent", "", "   "])
def test_get_account_unknown_or_empty_raises(conn: sqlite3.Connection, bad_id: str) -> None:
    """Looking up an unknown or empty account ID raises ValueError."""
    with pytest.raises(ValueError):
        get_account(conn, bad_id)


def test_transfer_cents_valid_atomic(conn: sqlite3.Connection) -> None:
    """Valid transfer updates both balances atomically and conserves total cents."""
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


@pytest.mark.parametrize("bad_amount", [0, -1, -50, True, False, 10.0])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection,
    bad_amount: object,
) -> None:
    """Non-positive, bool, or float transfer amounts raise ValueError without mutation."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-002", "alice", "bob", bad_amount)  # type: ignore[arg-type]

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250
    assert conn.execute("SELECT COUNT(*) FROM ledger_transactions").fetchone()[0] == 0


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    """Self-transfer raises ValueError without mutating balance or recording tx."""
    create_account(conn, "alice", 1000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-003", "alice", "alice", 100)
    assert get_account(conn, "alice").balance_cents == 1000
    assert conn.execute("SELECT COUNT(*) FROM ledger_transactions").fetchone()[0] == 0


@pytest.mark.parametrize("bad_tx_id", ["", "   "])
def test_transfer_cents_rejects_empty_tx_id(
    conn: sqlite3.Connection,
    bad_tx_id: str,
) -> None:
    """Empty or whitespace tx_id raises ValueError without mutation."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    with pytest.raises(ValueError):
        transfer_cents(conn, bad_tx_id, "alice", "bob", 100)
    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    """Unknown sender or recipient raises ValueError without mutation."""
    create_account(conn, "alice", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-004", "alice", "charlie", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-005", "charlie", "alice", 100)

    assert get_account(conn, "alice").balance_cents == 1000
    assert conn.execute("SELECT COUNT(*) FROM ledger_transactions").fetchone()[0] == 0


def test_transfer_cents_rejects_overdraft_without_partial_mutation(
    conn: sqlite3.Connection,
) -> None:
    """Overdraft raises ValueError and leaves both accounts and tx log untouched."""
    create_account(conn, "alice", 300)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-006", "alice", "bob", 301)

    assert get_account(conn, "alice").balance_cents == 300
    assert get_account(conn, "bob").balance_cents == 250
    assert conn.execute("SELECT COUNT(*) FROM ledger_transactions").fetchone()[0] == 0


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    """Reusing a committed tx_id raises ValueError without double-spending."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    transfer_cents(conn, "tx-007", "alice", "bob", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-007", "alice", "bob", 100)

    assert get_account(conn, "alice").balance_cents == 900
    assert get_account(conn, "bob").balance_cents == 350
    assert conn.execute("SELECT COUNT(*) FROM ledger_transactions").fetchone()[0] == 1
