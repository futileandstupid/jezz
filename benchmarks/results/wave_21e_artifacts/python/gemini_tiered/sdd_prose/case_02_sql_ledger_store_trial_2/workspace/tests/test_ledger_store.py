import sqlite3
from collections.abc import Iterator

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
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    try:
        yield connection
    finally:
        connection.close()


def _total_ledger_cents(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(SUM(balance_cents), 0) FROM accounts").fetchone()
    assert row is not None
    return int(row[0])


def test_init_ledger_schema_idempotent(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 500)
    init_ledger_schema(conn)
    init_ledger_schema(conn)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {"accounts", "transfers"}.issubset(tables)
    assert get_account(conn, "acct_alice") == AccountRecord(account_id="acct_alice", balance_cents=500)


def test_create_and_get_account(conn: sqlite3.Connection) -> None:
    alice = create_account(conn, "acct_alice", 1000)
    bob = create_account(conn, "acct_bob", 0)

    assert alice == AccountRecord(account_id="acct_alice", balance_cents=1000)
    assert bob == AccountRecord(account_id="acct_bob", balance_cents=0)
    assert get_account(conn, "acct_alice") == alice
    assert get_account(conn, "acct_bob") == bob


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_account_rejects_empty_or_whitespace_id(
    conn: sqlite3.Connection, bad_id: str
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)


@pytest.mark.parametrize("bad_cents", [-1, -100, True, False, 10.0, 0.5])
def test_create_account_rejects_invalid_cents(
    conn: sqlite3.Connection, bad_cents: object
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "acct_invalid", bad_cents)  # type: ignore[arg-type]


def test_create_account_rejects_duplicate(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 500)
    with pytest.raises(ValueError, match="already exists"):
        create_account(conn, "acct_alice", 999)
    assert get_account(conn, "acct_alice").balance_cents == 500


def test_get_account_rejects_empty_and_unknown(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        get_account(conn, "")
    with pytest.raises(ValueError):
        get_account(conn, "   ")
    with pytest.raises(ValueError, match="not found"):
        get_account(conn, "acct_missing")


def test_transfer_cents_success_and_conservation(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    receipt = transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 400)

    assert receipt == TransferReceipt(
        tx_id="tx_001",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )
    assert get_account(conn, "acct_alice").balance_cents == 600
    assert get_account(conn, "acct_bob").balance_cents == 650
    assert _total_ledger_cents(conn) == 1250


@pytest.mark.parametrize("bad_amount", [0, -1, -50, True, False, 10.0, 1.5])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection, bad_amount: object
) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_bad", "acct_alice", "acct_bob", bad_amount)  # type: ignore[arg-type]

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert get_account(conn, "acct_bob").balance_cents == 250


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)

    with pytest.raises(ValueError, match="Self-transfer"):
        transfer_cents(conn, "tx_self", "acct_alice", "acct_alice", 100)

    assert get_account(conn, "acct_alice").balance_cents == 1000


@pytest.mark.parametrize(
    ("tx_id", "sender", "recipient"),
    [
        ("", "acct_alice", "acct_bob"),
        ("   ", "acct_alice", "acct_bob"),
        ("tx_1", "", "acct_bob"),
        ("tx_1", "   ", "acct_bob"),
        ("tx_1", "acct_alice", ""),
        ("tx_1", "acct_alice", "   "),
    ],
)
def test_transfer_cents_rejects_empty_identifiers(
    conn: sqlite3.Connection, tx_id: str, sender: str, recipient: str
) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, tx_id, sender, recipient, 100)

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert get_account(conn, "acct_bob").balance_cents == 250


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)

    with pytest.raises(ValueError, match="Recipient account not found"):
        transfer_cents(conn, "tx_no_recip", "acct_alice", "acct_ghost", 100)
    with pytest.raises(ValueError, match="Sender account not found"):
        transfer_cents(conn, "tx_no_sender", "acct_ghost", "acct_alice", 100)

    assert get_account(conn, "acct_alice").balance_cents == 1000
    count = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()
    assert count is not None and count[0] == 0


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)
    transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 100)

    with pytest.raises(ValueError, match="Duplicate transaction ID"):
        transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 100)

    assert get_account(conn, "acct_alice").balance_cents == 900
    assert get_account(conn, "acct_bob").balance_cents == 350


def test_transfer_cents_rejects_overdraft(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 100)
    create_account(conn, "acct_bob", 250)

    with pytest.raises(ValueError, match="Insufficient funds"):
        transfer_cents(conn, "tx_over", "acct_alice", "acct_bob", 101)

    assert get_account(conn, "acct_alice").balance_cents == 100
    assert get_account(conn, "acct_bob").balance_cents == 250
    row = conn.execute("SELECT COUNT(*) FROM transfers WHERE tx_id = ?", ("tx_over",)).fetchone()
    assert row is not None and row[0] == 0


def test_transfer_cents_rolls_back_on_mid_transaction_error(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    # Abort when crediting acct_bob (after transfers insert and sender debit have run)
    conn.execute(
        """
        CREATE TRIGGER abort_bob_credit
        BEFORE UPDATE ON accounts
        WHEN NEW.account_id = 'acct_bob'
        BEGIN
            SELECT RAISE(ABORT, 'simulated failure on recipient credit');
        END;
        """
    )
    conn.commit()

    with pytest.raises(sqlite3.DatabaseError, match="simulated failure"):
        transfer_cents(conn, "tx_fail", "acct_alice", "acct_bob", 300)

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert get_account(conn, "acct_bob").balance_cents == 250
    assert _total_ledger_cents(conn) == 1250
    row = conn.execute("SELECT COUNT(*) FROM transfers WHERE tx_id = ?", ("tx_fail",)).fetchone()
    assert row is not None and row[0] == 0


def test_pydantic_models_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AccountRecord.model_validate({"account_id": "a", "balance_cents": 10, "extra": True})
    with pytest.raises(ValidationError):
        TransferReceipt.model_validate(
            {
                "tx_id": "tx_1",
                "sender_balance_cents": 90,
                "recipient_balance_cents": 110,
                "amount_cents": 10,
                "extra": "bad",
            }
        )


def test_sql_injection_is_contained(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)
    payload = "acct_alice' OR '1'='1"

    with pytest.raises(ValueError, match="not found"):
        get_account(conn, payload)

    assert get_account(conn, "acct_alice").balance_cents == 1000
