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
def ledger_conn() -> Iterator[sqlite3.Connection]:
    """Provide an initialized in-memory SQLite ledger connection."""
    conn = sqlite3.connect(":memory:")
    init_ledger_schema(conn)
    try:
        yield conn
    finally:
        conn.close()


def test_contract_strictness() -> None:
    """Verify Pydantic contracts forbid extra fields and reject float/bool coercion."""
    with pytest.raises(ValidationError):
        AccountRecord(account_id="alice", balance_cents=100, extra_field="nope")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="alice", balance_cents=100.0)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="alice", balance_cents=True)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="", balance_cents=0)

    with pytest.raises(ValidationError):
        AccountRecord(account_id="alice", balance_cents=-1)

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx_1",
            sender_balance_cents=0,
            recipient_balance_cents=100,
            amount_cents=100,
            unexpected=1,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx_1",
            sender_balance_cents=0,
            recipient_balance_cents=100,
            amount_cents=0,
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx_1",
            sender_balance_cents=0,
            recipient_balance_cents=100,
            amount_cents=10.5,  # type: ignore[arg-type]
        )


def test_init_ledger_schema_idempotent() -> None:
    """Verify repeated schema initialization preserves existing data."""
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        create_account(conn, "acct_alice", 1000)
        create_account(conn, "acct_bob", 250)
        transfer_cents(conn, "tx_init", "acct_alice", "acct_bob", 100)

        init_ledger_schema(conn)

        assert get_account(conn, "acct_alice") == AccountRecord(
            account_id="acct_alice", balance_cents=900
        )
        assert get_account(conn, "acct_bob") == AccountRecord(
            account_id="acct_bob", balance_cents=350
        )
    finally:
        conn.close()


def test_create_and_get_account(ledger_conn: sqlite3.Connection) -> None:
    """Verify account creation with zero/positive balances and retrieval."""
    alice = create_account(ledger_conn, "acct_alice", 1000)
    zero = create_account(ledger_conn, "acct_zero", 0)

    assert alice == AccountRecord(account_id="acct_alice", balance_cents=1000)
    assert zero == AccountRecord(account_id="acct_zero", balance_cents=0)
    assert get_account(ledger_conn, "acct_alice") == alice
    assert get_account(ledger_conn, "acct_zero") == zero


@pytest.mark.parametrize(
    ("account_id", "initial_cents"),
    [
        ("", 100),
        ("   ", 100),
        ("acct_neg", -1),
        ("acct_float", 10.0),
        ("acct_bool", True),
    ],
)
def test_create_account_rejects_invalid_inputs(
    ledger_conn: sqlite3.Connection,
    account_id: str,
    initial_cents: object,
) -> None:
    """Verify invalid account creation inputs raise ValueError without mutation."""
    create_account(ledger_conn, "acct_alice", 1000)

    with pytest.raises(ValueError):
        create_account(ledger_conn, account_id, initial_cents)  # type: ignore[arg-type]

    assert get_account(ledger_conn, "acct_alice").balance_cents == 1000


def test_create_account_rejects_duplicate(ledger_conn: sqlite3.Connection) -> None:
    """Verify duplicate account_id raises ValueError and preserves balance."""
    create_account(ledger_conn, "acct_alice", 1000)

    with pytest.raises(ValueError):
        create_account(ledger_conn, "acct_alice", 5000)

    assert get_account(ledger_conn, "acct_alice").balance_cents == 1000


def test_get_account_rejects_unknown_and_empty(ledger_conn: sqlite3.Connection) -> None:
    """Verify get_account raises ValueError for missing or empty IDs."""
    with pytest.raises(ValueError):
        get_account(ledger_conn, "acct_missing")

    with pytest.raises(ValueError):
        get_account(ledger_conn, "")

    with pytest.raises(ValueError):
        get_account(ledger_conn, "   ")


def test_transfer_cents_normal_and_drain(ledger_conn: sqlite3.Connection) -> None:
    """Verify standard transfer, full-balance drain, and cent conservation."""
    create_account(ledger_conn, "acct_alice", 1000)
    create_account(ledger_conn, "acct_bob", 250)
    create_account(ledger_conn, "acct_carol", 0)

    receipt1 = transfer_cents(ledger_conn, "tx_001", "acct_alice", "acct_bob", 400)
    assert receipt1 == TransferReceipt(
        tx_id="tx_001",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )

    receipt2 = transfer_cents(ledger_conn, "tx_drain", "acct_alice", "acct_carol", 600)
    assert receipt2 == TransferReceipt(
        tx_id="tx_drain",
        sender_balance_cents=0,
        recipient_balance_cents=600,
        amount_cents=600,
    )

    receipt3 = transfer_cents(ledger_conn, "tx_003", "acct_bob", "acct_carol", 150)
    assert receipt3.sender_balance_cents == 500
    assert receipt3.recipient_balance_cents == 750

    total_cents = (
        get_account(ledger_conn, "acct_alice").balance_cents
        + get_account(ledger_conn, "acct_bob").balance_cents
        + get_account(ledger_conn, "acct_carol").balance_cents
    )
    assert total_cents == 1250


@pytest.mark.parametrize(
    ("tx_id", "sender_id", "recipient_id", "amount_cents"),
    [
        ("tx_zero", "acct_alice", "acct_bob", 0),
        ("tx_neg", "acct_alice", "acct_bob", -50),
        ("tx_float", "acct_alice", "acct_bob", 10.0),
        ("tx_bool", "acct_alice", "acct_bob", True),
        ("", "acct_alice", "acct_bob", 10),
        ("   ", "acct_alice", "acct_bob", 10),
        ("tx_empty_s", "", "acct_bob", 10),
        ("tx_empty_r", "acct_alice", "   ", 10),
        ("tx_self", "acct_alice", "acct_alice", 100),
        ("tx_u1", "acct_alice", "acct_unknown", 100),
        ("tx_u2", "acct_unknown", "acct_alice", 100),
        ("tx_overdraft", "acct_alice", "acct_bob", 1001),
    ],
)
def test_transfer_cents_rejections_leave_state_unmodified(
    ledger_conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: object,
) -> None:
    """Verify invalid transfers raise ValueError and leave zero partial mutations."""
    create_account(ledger_conn, "acct_alice", 1000)
    create_account(ledger_conn, "acct_bob", 250)

    with pytest.raises(ValueError):
        transfer_cents(
            ledger_conn,
            tx_id,
            sender_id,
            recipient_id,
            amount_cents,  # type: ignore[arg-type]
        )

    assert get_account(ledger_conn, "acct_alice").balance_cents == 1000
    assert get_account(ledger_conn, "acct_bob").balance_cents == 250
    transfer_count = ledger_conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    assert transfer_count == 0


def test_transfer_cents_rejects_duplicate_tx_id(ledger_conn: sqlite3.Connection) -> None:
    """Verify duplicate tx_id raises ValueError without re-applying transfer."""
    create_account(ledger_conn, "acct_alice", 1000)
    create_account(ledger_conn, "acct_bob", 250)

    transfer_cents(ledger_conn, "tx_dup", "acct_alice", "acct_bob", 100)

    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, "tx_dup", "acct_alice", "acct_bob", 100)

    assert get_account(ledger_conn, "acct_alice").balance_cents == 900
    assert get_account(ledger_conn, "acct_bob").balance_cents == 350


def test_transfer_cents_rolls_back_on_mid_transfer_db_error(
    ledger_conn: sqlite3.Connection,
) -> None:
    """Verify a mid-transfer database error rolls back all balance mutations."""
    create_account(ledger_conn, "acct_alice", 1000)
    create_account(ledger_conn, "acct_bob", 250)

    ledger_conn.execute(
        """
        CREATE TRIGGER fail_transfer_insert
        BEFORE INSERT ON transfers
        BEGIN
            SELECT RAISE(ABORT, 'simulated failure');
        END;
        """
    )

    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        transfer_cents(ledger_conn, "tx_boom", "acct_alice", "acct_bob", 300)

    assert get_account(ledger_conn, "acct_alice").balance_cents == 1000
    assert get_account(ledger_conn, "acct_bob").balance_cents == 250
    transfer_count = ledger_conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    assert transfer_count == 0


def test_sql_injection_resistance(ledger_conn: sqlite3.Connection) -> None:
    """Verify SQL injection payloads are treated as literal identifiers."""
    create_account(ledger_conn, "acct_alice", 1000)
    payload = "bob'; DROP TABLE accounts; --"

    created = create_account(ledger_conn, payload, 500)
    assert created == AccountRecord(account_id=payload, balance_cents=500)
    assert get_account(ledger_conn, payload) == created

    receipt = transfer_cents(ledger_conn, "tx_sqli", payload, "acct_alice", 200)
    assert receipt.sender_balance_cents == 300
    assert receipt.recipient_balance_cents == 1200
    assert get_account(ledger_conn, "acct_alice").balance_cents == 1200
