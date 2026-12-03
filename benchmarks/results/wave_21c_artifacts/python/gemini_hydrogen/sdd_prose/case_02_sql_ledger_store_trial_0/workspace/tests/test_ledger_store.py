"""Unit tests for the ledger_store package."""

from collections.abc import Iterator
import sqlite3
from typing import Any

from pydantic import ValidationError
import pytest

from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    """Provide an initialized in-memory SQLite connection."""
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    try:
        yield connection
    finally:
        connection.close()


def _total_cents(connection: sqlite3.Connection) -> int:
    """Return the exact integer sum of all account balances."""
    row = connection.execute("SELECT COALESCE(SUM(balance_cents), 0) FROM accounts").fetchone()
    assert row is not None
    return int(row[0])


def _transfer_count(connection: sqlite3.Connection) -> int:
    """Return the number of recorded rows in transfers."""
    row = connection.execute("SELECT COUNT(*) FROM transfers").fetchone()
    assert row is not None
    return int(row[0])


def test_contracts_reject_extra_fields_and_non_ints() -> None:
    """AccountRecord and TransferReceipt forbid extra fields and float/bool coercion."""
    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "alice", "balance_cents": 100, "extra": 1})

    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "alice", "balance_cents": 10.5})

    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "alice", "balance_cents": True})

    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "tx-1",
                "sender_balance_cents": 50,
                "recipient_balance_cents": 150,
                "amount_cents": 50,
                "unexpected": "bad",
            }
        )

    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "tx-1",
                "sender_balance_cents": 50,
                "recipient_balance_cents": 150,
                "amount_cents": 50.0,
            }
        )


def test_init_ledger_schema_is_idempotent(conn: sqlite3.Connection) -> None:
    """Repeated init_ledger_schema calls preserve existing accounts and transfers."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    transfer_cents(conn, "tx-init", "alice", "bob", 100)

    init_ledger_schema(conn)
    init_ledger_schema(conn)

    assert get_account(conn, "alice") == AccountRecord(account_id="alice", balance_cents=900)
    assert get_account(conn, "bob") == AccountRecord(account_id="bob", balance_cents=350)
    assert _transfer_count(conn) == 1


def test_create_and_get_account(conn: sqlite3.Connection) -> None:
    """Accounts can be created with zero or positive integer cents and retrieved."""
    created_zero = create_account(conn, "zero", 0)
    created_alice = create_account(conn, "alice", 1000)

    assert created_zero == AccountRecord(account_id="zero", balance_cents=0)
    assert created_alice == AccountRecord(account_id="alice", balance_cents=1000)
    assert get_account(conn, "zero") == AccountRecord(account_id="zero", balance_cents=0)
    assert get_account(conn, "alice") == AccountRecord(account_id="alice", balance_cents=1000)


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_and_get_account_reject_empty_id(conn: sqlite3.Connection, bad_id: str) -> None:
    """Empty or whitespace-only account IDs raise ValueError."""
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)

    with pytest.raises(ValueError):
        get_account(conn, bad_id)


@pytest.mark.parametrize("bad_cents", [-1, -100, 12.5, True, False])
def test_create_account_rejects_invalid_initial_cents(
    conn: sqlite3.Connection, bad_cents: Any
) -> None:
    """Negative, float, or bool initial_cents values raise ValueError without inserting."""
    with pytest.raises(ValueError):
        create_account(conn, "alice", bad_cents)

    with pytest.raises(ValueError):
        get_account(conn, "alice")


def test_create_account_rejects_duplicate_without_overwriting(conn: sqlite3.Connection) -> None:
    """Duplicate account creation raises ValueError and preserves original balance."""
    create_account(conn, "alice", 1000)

    with pytest.raises(ValueError):
        create_account(conn, "alice", 5000)

    assert get_account(conn, "alice") == AccountRecord(account_id="alice", balance_cents=1000)


def test_get_account_rejects_unknown_account(conn: sqlite3.Connection) -> None:
    """Looking up an unknown account raises ValueError."""
    with pytest.raises(ValueError):
        get_account(conn, "unknown")


def test_transfer_cents_valid_and_conserves_total(conn: sqlite3.Connection) -> None:
    """Valid transfer updates both balances atomically and conserves total cents."""
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    total_before = _total_cents(conn)

    receipt = transfer_cents(conn, "tx-1", "alice", "bob", 400)

    assert receipt == TransferReceipt(
        tx_id="tx-1",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )
    assert get_account(conn, "alice").balance_cents == 600
    assert get_account(conn, "bob").balance_cents == 650
    assert _total_cents(conn) == total_before
    assert _transfer_count(conn) == 1


@pytest.mark.parametrize("bad_amount", [0, -1, -50, 10.5, True, False])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection, bad_amount: Any
) -> None:
    """Non-positive, float, or bool transfer amounts raise ValueError without mutation."""
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-bad-amt", "alice", "bob", bad_amount)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200
    assert _transfer_count(conn) == 0


@pytest.mark.parametrize("bad_tx_id", ["", "   "])
def test_transfer_cents_rejects_empty_tx_id(conn: sqlite3.Connection, bad_tx_id: str) -> None:
    """Empty or whitespace-only tx_id raises ValueError without mutation."""
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, bad_tx_id, "alice", "bob", 50)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200
    assert _transfer_count(conn) == 0


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    """Self-transfers raise ValueError without mutating balances or transfers."""
    create_account(conn, "alice", 500)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-self", "alice", "alice", 100)

    assert get_account(conn, "alice").balance_cents == 500
    assert _transfer_count(conn) == 0


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    """Unknown sender or recipient raises ValueError without mutation."""
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-missing-sender", "ghost", "bob", 50)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-missing-recip", "alice", "ghost", 50)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200
    assert _transfer_count(conn) == 0


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    """Duplicate tx_id raises ValueError without mutating balances."""
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)
    transfer_cents(conn, "tx-dup", "alice", "bob", 100)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-dup", "alice", "bob", 100)

    assert get_account(conn, "alice").balance_cents == 400
    assert get_account(conn, "bob").balance_cents == 300
    assert _transfer_count(conn) == 1


def test_transfer_cents_rejects_overdraft_and_rolls_back(conn: sqlite3.Connection) -> None:
    """Overdraft raises ValueError and leaves balances and transfers unchanged."""
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-overdraft", "alice", "bob", 501)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 200
    assert _transfer_count(conn) == 0
