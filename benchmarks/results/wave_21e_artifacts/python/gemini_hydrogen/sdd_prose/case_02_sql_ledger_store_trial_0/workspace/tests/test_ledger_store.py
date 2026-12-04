"""Unit tests for the ledger_store package."""

import sqlite3
from pathlib import Path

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


def _total_system_cents(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(SUM(balance_cents), 0) FROM accounts").fetchone()
    assert row is not None
    return int(row[0])


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    yield connection
    connection.close()


def test_contracts_forbid_extra_fields() -> None:
    account = AccountRecord(account_id="alice", balance_cents=100)
    assert account.account_id == "alice"
    assert account.balance_cents == 100

    receipt = TransferReceipt(
        tx_id="tx-1",
        sender_balance_cents=60,
        recipient_balance_cents=40,
        amount_cents=40,
    )
    assert receipt.tx_id == "tx-1"

    with pytest.raises(ValidationError):
        AccountRecord(account_id="alice", balance_cents=100, extra_field=1)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=60,
            recipient_balance_cents=40,
            amount_cents=40,
            unexpected="nope",  # type: ignore[call-arg]
        )


def test_init_ledger_schema_is_idempotent_and_preserves_data(tmp_path: Path) -> None:
    db_path = tmp_path / "ledger.db"
    file_conn = sqlite3.connect(db_path)
    try:
        init_ledger_schema(file_conn)
        create_account(file_conn, "alice", 5000)
        init_ledger_schema(file_conn)
        assert get_account(file_conn, "alice") == AccountRecord(
            account_id="alice",
            balance_cents=5000,
        )
    finally:
        file_conn.close()


def test_create_and_get_account(conn: sqlite3.Connection) -> None:
    alice = create_account(conn, "alice", 5000)
    bob = create_account(conn, "bob", 0)
    assert alice == AccountRecord(account_id="alice", balance_cents=5000)
    assert bob == AccountRecord(account_id="bob", balance_cents=0)
    assert get_account(conn, "alice") == alice
    assert get_account(conn, "bob") == bob


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_and_get_account_reject_empty_id(
    conn: sqlite3.Connection,
    bad_id: str,
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)
    with pytest.raises(ValueError):
        get_account(conn, bad_id)


@pytest.mark.parametrize("bad_amount", [-1, -100, True, False, 12.5])
def test_create_account_rejects_invalid_initial_cents(
    conn: sqlite3.Connection,
    bad_amount: object,
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "alice", bad_amount)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        get_account(conn, "alice")


def test_create_account_rejects_duplicate_without_overwrite(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "alice", 1000)
    with pytest.raises(ValueError):
        create_account(conn, "alice", 2000)
    assert get_account(conn, "alice").balance_cents == 1000


def test_get_account_rejects_unknown_account(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        get_account(conn, "missing")


def test_transfer_cents_succeeds_and_conserves_cents(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    before_total = _total_system_cents(conn)

    receipt = transfer_cents(conn, "tx-1", "alice", "bob", 400)
    assert receipt == TransferReceipt(
        tx_id="tx-1",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )
    assert get_account(conn, "alice").balance_cents == 600
    assert get_account(conn, "bob").balance_cents == 650
    assert _total_system_cents(conn) == before_total == 1250


@pytest.mark.parametrize("bad_amount", [0, -50, True, False, 10.0])
def test_transfer_cents_rejects_invalid_amounts(
    conn: sqlite3.Connection,
    bad_amount: object,
) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-bad", "alice", "bob", bad_amount)  # type: ignore[arg-type]

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-self", "alice", "alice", 100)
    assert get_account(conn, "alice").balance_cents == 1000


def test_transfer_cents_rejects_empty_and_duplicate_tx_id(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    transfer_cents(conn, "tx-1", "alice", "bob", 100)

    for bad_tx_id in ("", "   ", "tx-1"):
        with pytest.raises(ValueError):
            transfer_cents(conn, bad_tx_id, "alice", "bob", 100)

    assert get_account(conn, "alice").balance_cents == 900
    assert get_account(conn, "bob").balance_cents == 350


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-u1", "alice", "ghost", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-u2", "ghost", "alice", 100)

    assert get_account(conn, "alice").balance_cents == 1000


def test_transfer_cents_rejects_overdraft_without_mutation(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "alice", 300)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-od", "alice", "bob", 500)

    assert get_account(conn, "alice").balance_cents == 300
    assert get_account(conn, "bob").balance_cents == 250
    tx_count = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    assert tx_count == 0


def test_transfer_cents_rolls_back_on_mid_transaction_error(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    conn.execute(
        """
        CREATE TRIGGER abort_transfer_insert
        BEFORE INSERT ON transfers
        BEGIN
            SELECT RAISE(ABORT, 'simulated failure');
        END;
        """
    )
    conn.commit()

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-fail", "alice", "bob", 400)

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250
    assert _total_system_cents(conn) == 1250


def test_transfer_cents_uses_savepoint_when_already_in_transaction(
    conn: sqlite3.Connection,
) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    conn.execute("BEGIN")
    receipt = transfer_cents(conn, "tx-sp-ok", "alice", "bob", 200)
    assert receipt.sender_balance_cents == 800
    assert receipt.recipient_balance_cents == 450

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-sp-od", "alice", "bob", 9999)

    assert get_account(conn, "alice").balance_cents == 800
    assert get_account(conn, "bob").balance_cents == 450
    conn.commit()
    assert _total_system_cents(conn) == 1250
