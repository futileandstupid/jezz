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


@pytest.fixture()
def conn() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    try:
        yield connection
    finally:
        connection.close()


def test_init_ledger_schema_is_idempotent(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 5_000)
    init_ledger_schema(conn)
    init_ledger_schema(conn)
    record = get_account(conn, "acct_alice")
    assert record == AccountRecord(account_id="acct_alice", balance_cents=5_000)


def test_contracts_forbid_extra_fields_and_use_exact_ints() -> None:
    acct = AccountRecord(account_id="acct_1", balance_cents=1_000)
    assert type(acct.balance_cents) is int

    receipt = TransferReceipt(
        tx_id="tx_1",
        sender_balance_cents=500,
        recipient_balance_cents=1_500,
        amount_cents=500,
    )
    assert type(receipt.sender_balance_cents) is int
    assert type(receipt.recipient_balance_cents) is int
    assert type(receipt.amount_cents) is int

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct_1", balance_cents=1_000, extra="nope")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx_1",
            sender_balance_cents=500,
            recipient_balance_cents=1_500,
            amount_cents=500,
            extra="nope",  # type: ignore[call-arg]
        )


def test_create_and_get_account_positive_and_zero(conn: sqlite3.Connection) -> None:
    alice = create_account(conn, "acct_alice", 10_000)
    zero = create_account(conn, "acct_zero", 0)

    assert alice == AccountRecord(account_id="acct_alice", balance_cents=10_000)
    assert zero == AccountRecord(account_id="acct_zero", balance_cents=0)
    assert get_account(conn, "acct_alice") == alice
    assert get_account(conn, "acct_zero") == zero


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_and_get_account_reject_empty_id(
    conn: sqlite3.Connection,
    bad_id: str,
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)
    with pytest.raises(ValueError):
        get_account(conn, bad_id)


@pytest.mark.parametrize("bad_cents", [-1, -100, 10.5, 10.0, True, False])
def test_create_account_rejects_invalid_cents(
    conn: sqlite3.Connection,
    bad_cents: object,
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "acct_bad", bad_cents)  # type: ignore[arg-type]


def test_create_account_rejects_duplicate_without_mutation(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 5_000)
    with pytest.raises(ValueError):
        create_account(conn, "acct_alice", 9_999)
    assert get_account(conn, "acct_alice").balance_cents == 5_000


def test_get_account_rejects_unknown_id(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        get_account(conn, "acct_missing")


def test_transfer_cents_valid_and_conserves_cents(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 10_000)
    create_account(conn, "acct_bob", 2_500)
    create_account(conn, "acct_carol", 0)

    r1 = transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 3_500)
    assert r1 == TransferReceipt(
        tx_id="tx_001",
        sender_balance_cents=6_500,
        recipient_balance_cents=6_000,
        amount_cents=3_500,
    )

    r2 = transfer_cents(conn, "tx_002", "acct_bob", "acct_carol", 1_250)
    assert r2 == TransferReceipt(
        tx_id="tx_002",
        sender_balance_cents=4_750,
        recipient_balance_cents=1_250,
        amount_cents=1_250,
    )

    total = (
        get_account(conn, "acct_alice").balance_cents
        + get_account(conn, "acct_bob").balance_cents
        + get_account(conn, "acct_carol").balance_cents
    )
    assert total == 12_500


@pytest.mark.parametrize("bad_amount", [0, -1, -500, 12.5, 12.0, True, False])
def test_transfer_cents_rejects_invalid_amounts(
    conn: sqlite3.Connection,
    bad_amount: object,
) -> None:
    create_account(conn, "acct_alice", 10_000)
    create_account(conn, "acct_bob", 2_500)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_bad", "acct_alice", "acct_bob", bad_amount)  # type: ignore[arg-type]

    assert get_account(conn, "acct_alice").balance_cents == 10_000
    assert get_account(conn, "acct_bob").balance_cents == 2_500


@pytest.mark.parametrize(
    ("tx_id", "sender_id", "recipient_id"),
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
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
) -> None:
    create_account(conn, "acct_alice", 10_000)
    create_account(conn, "acct_bob", 2_500)

    with pytest.raises(ValueError):
        transfer_cents(conn, tx_id, sender_id, recipient_id, 100)

    assert get_account(conn, "acct_alice").balance_cents == 10_000
    assert get_account(conn, "acct_bob").balance_cents == 2_500


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 10_000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_self", "acct_alice", "acct_alice", 100)
    assert get_account(conn, "acct_alice").balance_cents == 10_000


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 10_000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_u1", "acct_ghost", "acct_alice", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_u2", "acct_alice", "acct_ghost", 100)

    assert get_account(conn, "acct_alice").balance_cents == 10_000


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 10_000)
    create_account(conn, "acct_bob", 2_500)

    transfer_cents(conn, "tx_dup", "acct_alice", "acct_bob", 1_000)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_dup", "acct_alice", "acct_bob", 1_000)

    assert get_account(conn, "acct_alice").balance_cents == 9_000
    assert get_account(conn, "acct_bob").balance_cents == 3_500


def test_transfer_cents_rejects_overdraft_without_mutation(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 500)
    create_account(conn, "acct_bob", 1_000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_overdraft", "acct_alice", "acct_bob", 501)

    assert get_account(conn, "acct_alice").balance_cents == 500
    assert get_account(conn, "acct_bob").balance_cents == 1_000
    row = conn.execute("SELECT 1 FROM transfers WHERE tx_id = ?", ("tx_overdraft",)).fetchone()
    assert row is None


@pytest.mark.parametrize("in_outer_tx", [False, True])
def test_transfer_cents_rolls_back_mid_transfer_failure(
    conn: sqlite3.Connection,
    in_outer_tx: bool,
) -> None:
    create_account(conn, "acct_alice", 1_000)
    create_account(conn, "acct_bob", 1_000)

    conn.execute(
        """
        CREATE TRIGGER abort_transfer_insert
        BEFORE INSERT ON transfers
        BEGIN
            SELECT RAISE(ABORT, 'injected failure');
        END;
        """
    )

    if in_outer_tx:
        conn.execute("BEGIN")

    with pytest.raises((ValueError, sqlite3.Error)):
        transfer_cents(conn, "tx_fail", "acct_alice", "acct_bob", 400)

    if in_outer_tx:
        conn.commit()

    assert get_account(conn, "acct_alice").balance_cents == 1_000
    assert get_account(conn, "acct_bob").balance_cents == 1_000
    row = conn.execute("SELECT 1 FROM transfers WHERE tx_id = ?", ("tx_fail",)).fetchone()
    assert row is None


def test_sql_injection_containment(conn: sqlite3.Connection) -> None:
    malicious_id = "alice'; DROP TABLE accounts; --"
    malicious_tx = "tx'; DROP TABLE transfers; --"

    created = create_account(conn, malicious_id, 2_000)
    assert created.account_id == malicious_id
    assert get_account(conn, malicious_id).balance_cents == 2_000

    create_account(conn, "acct_safe", 500)
    receipt = transfer_cents(conn, malicious_tx, malicious_id, "acct_safe", 750)
    assert receipt.tx_id == malicious_tx
    assert receipt.sender_balance_cents == 1_250
    assert receipt.recipient_balance_cents == 1_250

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert "accounts" in tables
    assert "transfers" in tables
