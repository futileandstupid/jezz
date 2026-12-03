from collections.abc import Iterator
import sqlite3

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
    """Provide a fresh, schema-initialized in-memory SQLite connection."""
    connection = sqlite3.connect(":memory:")
    init_ledger_schema(connection)
    try:
        yield connection
    finally:
        connection.close()


def test_init_ledger_schema_is_idempotent(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_existing", 500)
    init_ledger_schema(conn)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {"accounts", "transfers"}.issubset(tables)
    assert get_account(conn, "acct_existing") == AccountRecord(
        account_id="acct_existing", balance_cents=500
    )


def test_contracts_enforce_strict_types_and_bounds() -> None:
    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct_1", balance_cents=100, extra_field="nope")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct_1", balance_cents=100.0)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct_1", balance_cents=True)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct_1", balance_cents=-1)

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx_1",
            sender_balance_cents=100,
            recipient_balance_cents=200,
            amount_cents=50,
            unexpected=1,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx_1",
            sender_balance_cents=100.5,  # type: ignore[arg-type]
            recipient_balance_cents=200,
            amount_cents=50,
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx_1",
            sender_balance_cents=100,
            recipient_balance_cents=200,
            amount_cents=0,
        )


def test_create_and_get_account(conn: sqlite3.Connection) -> None:
    created = create_account(conn, "acct_alice", 10000)
    assert created == AccountRecord(account_id="acct_alice", balance_cents=10000)
    assert get_account(conn, "acct_alice") == created

    zero_acct = create_account(conn, "acct_zero", 0)
    assert zero_acct == AccountRecord(account_id="acct_zero", balance_cents=0)
    assert get_account(conn, "acct_zero") == zero_acct


@pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
def test_create_account_rejects_empty_id(conn: sqlite3.Connection, bad_id: str) -> None:
    with pytest.raises(ValueError):
        create_account(conn, bad_id, 100)

    count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    assert count == 0


@pytest.mark.parametrize("bad_cents", [-1, -100, 10.5, 10.0, True, False])
def test_create_account_rejects_invalid_cents(
    conn: sqlite3.Connection, bad_cents: object
) -> None:
    with pytest.raises(ValueError):
        create_account(conn, "acct_bad", bad_cents)  # type: ignore[arg-type]

    count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    assert count == 0


def test_create_account_rejects_duplicate_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 500)
    with pytest.raises(ValueError):
        create_account(conn, "acct_alice", 1000)

    assert get_account(conn, "acct_alice").balance_cents == 500


def test_get_account_rejects_unknown_or_empty_id(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        get_account(conn, "acct_missing")

    with pytest.raises(ValueError):
        get_account(conn, "   ")


def test_transfer_cents_valid_and_conserves_total(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    receipt = transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 400)
    assert receipt == TransferReceipt(
        tx_id="tx_001",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )
    alice = get_account(conn, "acct_alice")
    bob = get_account(conn, "acct_bob")
    assert alice.balance_cents == 600
    assert bob.balance_cents == 650
    assert alice.balance_cents + bob.balance_cents == 1250


@pytest.mark.parametrize("bad_amount", [0, -1, -50, 12.5, 10.0, True, False])
def test_transfer_cents_rejects_invalid_amount(
    conn: sqlite3.Connection, bad_amount: object
) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_bad", "acct_alice", "acct_bob", bad_amount)  # type: ignore[arg-type]

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert get_account(conn, "acct_bob").balance_cents == 250
    assert conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("tx_id", "sender_id", "recipient_id"),
    [
        ("", "acct_alice", "acct_bob"),
        ("   ", "acct_alice", "acct_bob"),
        ("tx_1", "", "acct_bob"),
        ("tx_1", "acct_alice", "  "),
    ],
)
def test_transfer_cents_rejects_empty_identifiers(
    conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str
) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(conn, tx_id, sender_id, recipient_id, 100)

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert get_account(conn, "acct_bob").balance_cents == 250


def test_transfer_cents_rejects_self_transfer(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_self", "acct_alice", "acct_alice", 100)

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 0


def test_transfer_cents_rejects_unknown_accounts(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_u1", "acct_alice", "acct_unknown", 100)
    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_u2", "acct_unknown", "acct_alice", 100)

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 0


def test_transfer_cents_rejects_duplicate_tx_id(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)
    transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 400)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 100)

    assert get_account(conn, "acct_alice").balance_cents == 600
    assert get_account(conn, "acct_bob").balance_cents == 650


def test_transfer_cents_rejects_overdraft(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 500)
    create_account(conn, "acct_bob", 200)

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx_overdraft", "acct_alice", "acct_bob", 501)

    assert get_account(conn, "acct_alice").balance_cents == 500
    assert get_account(conn, "acct_bob").balance_cents == 200
    assert conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 0


def test_transfer_cents_rolls_back_on_mid_transfer_error(conn: sqlite3.Connection) -> None:
    create_account(conn, "acct_alice", 1000)
    create_account(conn, "acct_bob", 250)

    conn.execute(
        """
        CREATE TRIGGER fail_recipient_credit
        BEFORE UPDATE ON accounts
        WHEN NEW.account_id = 'acct_bob'
        BEGIN
            SELECT RAISE(ABORT, 'simulated recipient failure');
        END
        """
    )

    with pytest.raises(sqlite3.DatabaseError):
        transfer_cents(conn, "tx_fail", "acct_alice", "acct_bob", 300)

    assert get_account(conn, "acct_alice").balance_cents == 1000
    assert get_account(conn, "acct_bob").balance_cents == 250
    assert conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 0


def test_parameterized_queries_resist_sql_injection(conn: sqlite3.Connection) -> None:
    malicious_id = "alice'; DROP TABLE accounts; --"
    malicious_tx = "tx'; DELETE FROM accounts; --"

    created = create_account(conn, malicious_id, 750)
    assert created.account_id == malicious_id
    assert get_account(conn, malicious_id).balance_cents == 750

    create_account(conn, "acct_bob", 100)
    receipt = transfer_cents(conn, malicious_tx, malicious_id, "acct_bob", 250)
    assert receipt.tx_id == malicious_tx
    assert get_account(conn, malicious_id).balance_cents == 500
    assert get_account(conn, "acct_bob").balance_cents == 350
