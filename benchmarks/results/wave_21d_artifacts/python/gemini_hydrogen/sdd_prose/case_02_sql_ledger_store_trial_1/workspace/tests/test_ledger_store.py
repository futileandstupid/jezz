from collections.abc import Iterator
from pathlib import Path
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
def memory_conn() -> Iterator[sqlite3.Connection]:
    """Provide an initialized in-memory SQLite connection."""
    conn = sqlite3.connect(":memory:")
    init_ledger_schema(conn)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def file_conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Provide an initialized file-backed SQLite connection."""
    db_path = tmp_path / "ledger.db"
    conn = sqlite3.connect(db_path)
    init_ledger_schema(conn)
    try:
        yield conn
    finally:
        conn.close()


def _total_cents(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(SUM(balance_cents), 0) FROM accounts").fetchone()
    assert row is not None
    return int(row[0])


class TestContracts:
    def test_account_record_rejects_bool_float_and_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            AccountRecord(account_id="acct-1", balance_cents=True)
        with pytest.raises(ValidationError):
            AccountRecord(account_id="acct-1", balance_cents=10.5)  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            AccountRecord(account_id="acct-1", balance_cents=100, unexpected="nope")

    def test_account_record_is_frozen(self) -> None:
        record = AccountRecord(account_id="acct-1", balance_cents=100)
        with pytest.raises(ValidationError):
            record.balance_cents = 200  # type: ignore[misc]

    def test_transfer_receipt_rejects_bool_float_and_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            TransferReceipt(
                tx_id="tx-1",
                sender_balance_cents=False,
                recipient_balance_cents=100,
                amount_cents=50,
            )
        with pytest.raises(ValidationError):
            TransferReceipt(
                tx_id="tx-1",
                sender_balance_cents=50,
                recipient_balance_cents=100,
                amount_cents=50.0,  # type: ignore[arg-type]
            )
        with pytest.raises(ValidationError):
            TransferReceipt(
                tx_id="tx-1",
                sender_balance_cents=50,
                recipient_balance_cents=100,
                amount_cents=50,
                extra_field=1,
            )

    def test_transfer_receipt_is_frozen(self) -> None:
        receipt = TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=50,
            recipient_balance_cents=100,
            amount_cents=50,
        )
        with pytest.raises(ValidationError):
            receipt.amount_cents = 99  # type: ignore[misc]


class TestSchemaInitialization:
    def test_init_schema_is_idempotent_and_preserves_data(self, file_conn: sqlite3.Connection) -> None:
        create_account(file_conn, "acct-alice", 1000)
        create_account(file_conn, "acct-bob", 250)
        transfer_cents(file_conn, "tx-001", "acct-alice", "acct-bob", 400)

        init_ledger_schema(file_conn)
        init_ledger_schema(file_conn)

        assert get_account(file_conn, "acct-alice") == AccountRecord(account_id="acct-alice", balance_cents=600)
        assert get_account(file_conn, "acct-bob") == AccountRecord(account_id="acct-bob", balance_cents=650)
        tx_count = file_conn.execute("SELECT COUNT(*) FROM transfers").fetchone()
        assert tx_count == (1,)

    def test_init_schema_rejects_invalid_connection(self) -> None:
        with pytest.raises(ValueError):
            init_ledger_schema("not-a-conn")  # type: ignore[arg-type]


class TestAccounts:
    def test_create_and_get_zero_and_positive_balances(self, memory_conn: sqlite3.Connection) -> None:
        alice = create_account(memory_conn, "acct-alice", 1000)
        zero = create_account(memory_conn, "acct-zero", 0)

        assert alice == AccountRecord(account_id="acct-alice", balance_cents=1000)
        assert zero == AccountRecord(account_id="acct-zero", balance_cents=0)
        assert get_account(memory_conn, "acct-alice") == alice
        assert get_account(memory_conn, "acct-zero") == zero

    @pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
    def test_create_account_rejects_empty_or_whitespace_id(
        self, memory_conn: sqlite3.Connection, bad_id: str
    ) -> None:
        with pytest.raises(ValueError):
            create_account(memory_conn, bad_id, 100)

    @pytest.mark.parametrize("bad_cents", [-1, -100, True, False, 10.0])
    def test_create_account_rejects_invalid_cents(
        self, memory_conn: sqlite3.Connection, bad_cents: object
    ) -> None:
        with pytest.raises(ValueError):
            create_account(memory_conn, "acct-bad", bad_cents)  # type: ignore[arg-type]

    def test_create_account_rejects_duplicate_without_mutation(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 1000)
        with pytest.raises(ValueError):
            create_account(memory_conn, "acct-alice", 5000)
        assert get_account(memory_conn, "acct-alice").balance_cents == 1000

    def test_get_account_rejects_unknown_and_empty(self, memory_conn: sqlite3.Connection) -> None:
        with pytest.raises(ValueError):
            get_account(memory_conn, "acct-missing")
        with pytest.raises(ValueError):
            get_account(memory_conn, "")
        with pytest.raises(ValueError):
            get_account(memory_conn, "   ")


class TestTransfers:
    def test_successful_atomic_transfer_conserves_cents(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 1000)
        create_account(memory_conn, "acct-bob", 250)

        receipt = transfer_cents(memory_conn, "tx-001", "acct-alice", "acct-bob", 400)

        assert receipt == TransferReceipt(
            tx_id="tx-001",
            sender_balance_cents=600,
            recipient_balance_cents=650,
            amount_cents=400,
        )
        assert get_account(memory_conn, "acct-alice").balance_cents == 600
        assert get_account(memory_conn, "acct-bob").balance_cents == 650
        assert _total_cents(memory_conn) == 1250

    @pytest.mark.parametrize("bad_amount", [0, -1, -50, True, False, 25.5])
    def test_reject_non_positive_or_non_int_amount(
        self, memory_conn: sqlite3.Connection, bad_amount: object
    ) -> None:
        create_account(memory_conn, "acct-alice", 1000)
        create_account(memory_conn, "acct-bob", 250)

        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "tx-002", "acct-alice", "acct-bob", bad_amount)  # type: ignore[arg-type]

        assert get_account(memory_conn, "acct-alice").balance_cents == 1000
        assert get_account(memory_conn, "acct-bob").balance_cents == 250
        assert _total_cents(memory_conn) == 1250

    def test_reject_self_transfer(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 1000)
        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "tx-003", "acct-alice", "acct-alice", 100)
        assert get_account(memory_conn, "acct-alice").balance_cents == 1000

    def test_reject_unknown_sender_or_recipient(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 1000)

        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "tx-004", "acct-alice", "acct-ghost", 100)
        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "tx-005", "acct-ghost", "acct-alice", 100)

        assert get_account(memory_conn, "acct-alice").balance_cents == 1000
        assert _total_cents(memory_conn) == 1000

    def test_reject_empty_tx_id(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 1000)
        create_account(memory_conn, "acct-bob", 250)

        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "", "acct-alice", "acct-bob", 100)
        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "   ", "acct-alice", "acct-bob", 100)

        assert _total_cents(memory_conn) == 1250

    def test_reject_duplicate_tx_id_without_double_spend(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 1000)
        create_account(memory_conn, "acct-bob", 250)
        transfer_cents(memory_conn, "tx-001", "acct-alice", "acct-bob", 400)

        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "tx-001", "acct-alice", "acct-bob", 100)

        assert get_account(memory_conn, "acct-alice").balance_cents == 600
        assert get_account(memory_conn, "acct-bob").balance_cents == 650
        assert _total_cents(memory_conn) == 1250

    def test_reject_overdraft_without_partial_mutation(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 600)
        create_account(memory_conn, "acct-bob", 650)

        with pytest.raises(ValueError):
            transfer_cents(memory_conn, "tx-006", "acct-alice", "acct-bob", 601)

        assert get_account(memory_conn, "acct-alice").balance_cents == 600
        assert get_account(memory_conn, "acct-bob").balance_cents == 650
        assert _total_cents(memory_conn) == 1250

    def test_mid_transfer_sql_failure_rolls_back_completely(self, memory_conn: sqlite3.Connection) -> None:
        create_account(memory_conn, "acct-alice", 1000)
        create_account(memory_conn, "acct-bob", 250)
        memory_conn.execute(
            """
            CREATE TRIGGER fail_bob_credit
            BEFORE UPDATE ON accounts
            WHEN NEW.account_id = 'acct-bob'
            BEGIN
                SELECT RAISE(ABORT, 'simulated mid-transfer SQL failure');
            END;
            """
        )
        memory_conn.commit()

        with pytest.raises(sqlite3.DatabaseError, match="simulated mid-transfer SQL failure"):
            transfer_cents(memory_conn, "tx-007", "acct-alice", "acct-bob", 400)

        assert get_account(memory_conn, "acct-alice").balance_cents == 1000
        assert get_account(memory_conn, "acct-bob").balance_cents == 250
        assert _total_cents(memory_conn) == 1250
        tx_count = memory_conn.execute("SELECT COUNT(*) FROM transfers WHERE tx_id = 'tx-007'").fetchone()
        assert tx_count == (0,)
