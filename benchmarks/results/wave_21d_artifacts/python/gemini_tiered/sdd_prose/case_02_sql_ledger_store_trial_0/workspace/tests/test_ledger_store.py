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
    yield connection
    connection.close()


def _total_cents(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(SUM(balance_cents), 0) FROM accounts").fetchone()
    assert row is not None
    return int(row[0])


def test_contract_models_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AccountRecord(account_id="a1", balance_cents=100, extra_field="nope")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx1",
            sender_balance_cents=90,
            recipient_balance_cents=110,
            amount_cents=10,
            unexpected=1,  # type: ignore[call-arg]
        )


@pytest.mark.parametrize("bad_value", [True, False, 1.5, "100", None])
def test_contract_models_reject_non_exact_int_cents(bad_value: Any) -> None:
    with pytest.raises(ValidationError):
        AccountRecord(account_id="a1", balance_cents=bad_value)

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx1",
            sender_balance_cents=bad_value,
            recipient_balance_cents=100,
            amount_cents=10,
        )
    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx1",
            sender_balance_cents=90,
            recipient_balance_cents=bad_value,
            amount_cents=10,
        )
    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx1",
            sender_balance_cents=90,
            recipient_balance_cents=100,
            amount_cents=bad_value,
        )


def test_init_ledger_schema_is_idempotent_and_preserves_rows(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 200)
    transfer_cents(conn, "tx-init-1", "alice", "bob", 100)

    init_ledger_schema(conn)
    init_ledger_schema(conn)

    assert get_account(conn, "alice") == AccountRecord(account_id="alice", balance_cents=400)
    assert get_account(conn, "bob") == AccountRecord(account_id="bob", balance_cents=300)
    transfer_count = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()
    assert transfer_count == (1,)


def test_create_and_get_account_positive_and_zero_balance(conn: sqlite3.Connection) -> None:
    acct = create_account(conn, "acct-1", 1000)
    assert acct == AccountRecord(account_id="acct-1", balance_cents=1000)
    assert get_account(conn, "acct-1") == acct

    zero_acct = create_account(conn, "acct-zero", 0)
    assert zero_acct == AccountRecord(account_id="acct-zero", balance_cents=0)
    assert get_account(conn, "acct-zero") == zero_acct


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_account_rejects_empty_or_whitespace_id(
    conn: sqlite3.Connection,
    bad_id: str,
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)

    count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()
    assert count == (0,)


@pytest.mark.parametrize("bad_cents", [-1, -100, True, False, 10.5, "50"])
def test_create_account_rejects_invalid_initial_cents(
    conn: sqlite3.Connection,
    bad_cents: Any,
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "acct-bad", bad_cents)

    count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()
    assert count == (0,)


def test_create_account_rejects_duplicate_without_mutation(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct-1", 500)
    with pytest.raises(ValueError):
        create_account(conn, "acct-1", 900)

    assert get_account(conn, "acct-1") == AccountRecord(account_id="acct-1", balance_cents=500)


def test_get_account_rejects_unknown_or_empty_id(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        get_account(conn, "missing")
    with pytest.raises(ValueError):
        get_account(conn, "")
    with pytest.raises(ValueError):
        get_account(conn, "   ")


def test_transfer_cents_valid_and_conserves_total(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    create_account(conn, "carol", 0)
    initial_total = _total_cents(conn)

    receipt1 = transfer_cents(conn, "tx-001", "alice", "bob", 400)
    assert receipt1 == TransferReceipt(
        tx_id="tx-001",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )
    assert _total_cents(conn) == initial_total

    receipt2 = transfer_cents(conn, "tx-002", "bob", "carol", 650)
    assert receipt2 == TransferReceipt(
        tx_id="tx-002",
        sender_balance_cents=0,
        recipient_balance_cents=650,
        amount_cents=650,
    )
    assert _total_cents(conn) == initial_total
    assert get_account(conn, "alice").balance_cents == 600
    assert get_account(conn, "bob").balance_cents == 0
    assert get_account(conn, "carol").balance_cents == 650


@pytest.mark.parametrize("bad_tx_id", ["", "   ", "\n"])
def test_transfer_cents_rejects_empty_tx_id(
    conn: sqlite3.Connection,
    bad_tx_id: str,
) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, bad_tx_id, "alice", "bob", 100)

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250


@pytest.mark.parametrize("bad_amount", [0, -1, -50, True, False, 12.34, "10"])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection,
    bad_amount: Any,
) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-bad-amt", "alice", "bob", bad_amount)

    assert get_account(conn, "alice").balance_cents == 1000
    assert get_account(conn, "bob").balance_cents == 250


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-self", "alice", "alice", 100)

    assert get_account(conn, "alice").balance_cents == 1000


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-u1", "ghost", "alice", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-u2", "alice", "ghost", 100)

    assert get_account(conn, "alice").balance_cents == 1000


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 1000)
    create_account(conn, "bob", 250)
    transfer_cents(conn, "tx-dup", "alice", "bob", 100)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-dup", "alice", "bob", 100)

    assert get_account(conn, "alice").balance_cents == 900
    assert get_account(conn, "bob").balance_cents == 350


def test_transfer_cents_rejects_overdraft_and_allows_tx_id_reuse(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 100)
    create_account(conn, "bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-over", "alice", "bob", 101)

    assert get_account(conn, "alice").balance_cents == 100
    assert get_account(conn, "bob").balance_cents == 200
    assert _total_cents(conn) == 300

    receipt = transfer_cents(conn, "tx-over", "alice", "bob", 50)
    assert receipt.amount_cents == 50
    assert get_account(conn, "alice").balance_cents == 50
    assert get_account(conn, "bob").balance_cents == 250
    assert _total_cents(conn) == 300


def test_transfer_cents_rolls_back_mid_transaction_failure(conn: sqlite3.Connection) -> None:
    create_account(conn, "alice", 500)
    create_account(conn, "bob", 100)

    # Trigger a mid-transaction SQLite error during the recipient credit step,
    # after the transfer row has been inserted and the sender has been debited.
    conn.execute(
        """
        CREATE TRIGGER fail_bob_credit
        BEFORE UPDATE OF balance_cents ON accounts
        WHEN NEW.account_id = 'bob'
        BEGIN
            SELECT RAISE(ABORT, 'simulated mid-transaction failure');
        END;
        """
    )

    with pytest.raises(sqlite3.DatabaseError, match="simulated mid-transaction failure"):
        transfer_cents(conn, "tx-fail-mid", "alice", "bob", 200)

    assert get_account(conn, "alice").balance_cents == 500
    assert get_account(conn, "bob").balance_cents == 100
    assert _total_cents(conn) == 600
    tx_rows = conn.execute(
        "SELECT COUNT(*) FROM transfers WHERE tx_id = ?",
        ("tx-fail-mid",),
    ).fetchone()
    assert tx_rows == (0,)


def test_sql_injection_payload_is_contained(conn: sqlite3.Connection) -> None:
    payload = "a'); DROP TABLE accounts; --"
    created = create_account(conn, payload, 750)
    assert created == AccountRecord(account_id=payload, balance_cents=750)
    assert get_account(conn, payload) == AccountRecord(account_id=payload, balance_cents=750)

    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'accounts'"
    ).fetchone()
    assert tables == ("accounts",)
