"""Unit tests for the ledger_store package."""

from collections.abc import Iterator
import sqlite3
from typing import Any, cast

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
    """Provide a fresh initialized in-memory SQLite ledger connection."""
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    try:
        yield connection
    finally:
        connection.close()


def test_init_ledger_schema_is_idempotent() -> None:
    """Calling init_ledger_schema twice succeeds and creates expected tables."""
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


def test_contracts_forbid_extra_fields() -> None:
    """AccountRecord and TransferReceipt reject unexpected fields."""
    with pytest.raises(ValidationError):
        AccountRecord.model_validate(
            {"account_id": "a1", "balance_cents": 100, "currency": "USD"}
        )

    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "tx-1",
                "sender_balance_cents": 50,
                "recipient_balance_cents": 150,
                "amount_cents": 50,
                "extra": True,
            }
        )


def test_create_and_get_account(conn: sqlite3.Connection) -> None:
    """Accounts can be created with zero or positive balances and retrieved."""
    zero_acct = create_account(conn, "acct-zero", 0)
    pos_acct = create_account(conn, "acct-1", 1500)

    assert zero_acct == AccountRecord(account_id="acct-zero", balance_cents=0)
    assert pos_acct == AccountRecord(account_id="acct-1", balance_cents=1500)
    assert get_account(conn, "acct-zero") == zero_acct
    assert get_account(conn, "acct-1") == pos_acct


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_and_get_account_reject_empty_id(
    conn: sqlite3.Connection, bad_id: str
) -> None:
    """Empty or whitespace-only account_id raises ValueError without DB mutation."""
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)

    with pytest.raises(ValueError):
        get_account(conn, bad_id)

    count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    assert count == 0


def test_create_account_rejects_negative_and_invalid_types(
    conn: sqlite3.Connection,
) -> None:
    """Negative, float, and bool initial_cents are rejected with ValueError."""
    with pytest.raises(ValueError):
        create_account(conn, "acct-neg", -1)
    with pytest.raises(ValueError):
        get_account(conn, "acct-neg")

    with pytest.raises(ValueError):
        create_account(conn, "acct-float", cast(Any, 10.5))
    with pytest.raises(ValueError):
        create_account(conn, "acct-bool", cast(Any, True))


def test_create_account_rejects_duplicate_and_preserves_balance(
    conn: sqlite3.Connection,
) -> None:
    """Duplicate account creation raises ValueError and preserves existing balance."""
    create_account(conn, "acct-dup", 500)
    with pytest.raises(ValueError):
        create_account(conn, "acct-dup", 900)

    assert get_account(conn, "acct-dup") == AccountRecord(
        account_id="acct-dup", balance_cents=500
    )


def test_get_account_unknown_raises_value_error(conn: sqlite3.Connection) -> None:
    """Looking up a nonexistent account raises ValueError."""
    with pytest.raises(ValueError):
        get_account(conn, "missing")


def test_transfer_cents_atomic_and_conserves_total(
    conn: sqlite3.Connection,
) -> None:
    """Transfers update balances atomically and conserve total system cents."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    create_account(conn, "carol", 0)

    receipt1 = transfer_cents(conn, "tx-1", "alice", "bob", 400)
    assert receipt1 == TransferReceipt(
        tx_id="tx-1",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )

    receipt2 = transfer_cents(conn, "tx-2", "bob", "carol", 150)
    assert receipt2 == TransferReceipt(
        tx_id="tx-2",
        sender_balance_cents=500,
        recipient_balance_cents=150,
        amount_cents=150,
    )

    total_cents = (
        get_account(conn, "alice").balance_cents
        + get_account(conn, "bob").balance_cents
        + get_account(conn, "carol").balance_cents
    )
    assert total_cents == 1250


@pytest.mark.parametrize("bad_amount", [0, -50, cast(Any, 12.5), cast(Any, False)])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection, bad_amount: Any
) -> None:
    """Non-positive, float, or bool transfer amounts raise ValueError."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-bad", "alice", "bob", bad_amount)

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250


def test_transfer_cents_rejects_empty_tx_id_and_self_transfer(
    conn: sqlite3.Connection,
) -> None:
    """Empty tx_id and self-transfers raise ValueError without mutating state."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "   ", "alice", "bob", 100)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-self", "alice", "alice", 100)

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250


def test_transfer_cents_rejects_unknown_accounts(
    conn: sqlite3.Connection,
) -> None:
    """Transfers involving unknown sender or recipient raise ValueError."""
    create_account(conn, "alice", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-unknown-rcpt", "alice", "ghost", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-unknown-sndr", "ghost", "alice", 100)

    assert get_account(conn, "alice").balance_cents == 1000
    tx_count = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    assert tx_count == 0


def test_transfer_cents_rejects_duplicate_tx_id(
    conn: sqlite3.Connection,
) -> None:
    """Reusing tx_id raises ValueError without re-applying the transfer."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    transfer_cents(conn, "tx-1", "alice", "bob", 400)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-1", "alice", "bob", 100)

    assert get_account(conn, "alice").balance_cents == 600
    assert get_account(conn, "bob").balance_cents == 650


def test_transfer_cents_rejects_overdraft(conn: sqlite3.Connection) -> None:
    """Overdraft attempt raises ValueError with zero partial mutations."""
    create_account(conn, "alice", 300)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-over", "alice", "bob", 301)

    assert get_account(conn, "alice").balance_cents == 300
    assert get_account(conn, "bob").balance_cents == 250
    tx_count = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    assert tx_count == 0


def test_transfer_cents_rolls_back_on_mid_transfer_sql_failure(
    conn: sqlite3.Connection,
) -> None:
    """A failure during transfers INSERT rolls back prior account updates."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    conn.execute(
        """
        CREATE TRIGGER fail_transfer_insert
        BEFORE INSERT ON transfers
        BEGIN
            SELECT RAISE(ABORT, 'simulated mid-transfer failure');
        END;
        """
    )

    with pytest.raises(ValueError, match="simulated mid-transfer failure"):
        transfer_cents(conn, "tx-fail", "alice", "bob", 400)

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250
    tx_count = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    assert tx_count == 0
