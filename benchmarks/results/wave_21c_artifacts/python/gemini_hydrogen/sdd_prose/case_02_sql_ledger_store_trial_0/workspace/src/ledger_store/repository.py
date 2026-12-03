"""SQLite persistence and atomic transaction operations for ledger_store."""

from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_non_empty_id(value: str, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: int, field_name: str, *, allow_zero: bool) -> int:
    """Ensure a monetary cent amount is an exact integer within allowed bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact integer, got {type(value).__name__}")
    if allow_zero:
        if value < 0:
            raise ValueError(f"{field_name} must be >= 0, got {value}")
    elif value <= 0:
        raise ValueError(f"{field_name} must be > 0, got {value}")
    return value


@contextmanager
def _atomic_unit(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a database unit of work atomically with full rollback on error."""
    if conn.in_transaction:
        conn.execute("SAVEPOINT ledger_op")
        try:
            yield
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT ledger_op")
            conn.execute("RELEASE SAVEPOINT ledger_op")
            raise
        conn.execute("RELEASE SAVEPOINT ledger_op")
        return

    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except Exception:
        conn.rollback()
        raise
    conn.commit()


def _fetch_balance_cents(conn: sqlite3.Connection, account_id: str, role: str) -> int:
    """Fetch an account's integer cent balance or raise ValueError if missing."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"{role} account not found: {account_id!r}")
    return int(row[0])


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently create the accounts and transfers tables in SQLite."""
    with _atomic_unit(conn):
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                account_id TEXT PRIMARY KEY,
                balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transfers (
                tx_id TEXT PRIMARY KEY,
                sender_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
                FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
            )
            """
        )


def create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord:
    """Create a new ledger account with an initial non-negative integer cent balance."""
    valid_id = _validate_non_empty_id(account_id, "account_id")
    valid_cents = _validate_exact_int(initial_cents, "initial_cents", allow_zero=True)

    try:
        with _atomic_unit(conn):
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (valid_id, valid_cents),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"Account already exists: {valid_id!r}") from exc

    return AccountRecord(account_id=valid_id, balance_cents=valid_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing ledger account by identifier."""
    valid_id = _validate_non_empty_id(account_id, "account_id")
    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (valid_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account not found: {valid_id!r}")
    return AccountRecord(account_id=str(row[0]), balance_cents=int(row[1]))


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer exact integer cents between two distinct accounts."""
    valid_tx_id = _validate_non_empty_id(tx_id, "tx_id")
    valid_sender_id = _validate_non_empty_id(sender_id, "sender_id")
    valid_recipient_id = _validate_non_empty_id(recipient_id, "recipient_id")
    valid_amount = _validate_exact_int(amount_cents, "amount_cents", allow_zero=False)

    if valid_sender_id == valid_recipient_id:
        raise ValueError("Self-transfers are not permitted")

    try:
        with _atomic_unit(conn):
            existing_tx = conn.execute(
                "SELECT 1 FROM transfers WHERE tx_id = ?",
                (valid_tx_id,),
            ).fetchone()
            if existing_tx is not None:
                raise ValueError(f"Duplicate transaction ID: {valid_tx_id!r}")

            sender_balance = _fetch_balance_cents(conn, valid_sender_id, "Sender")
            recipient_balance = _fetch_balance_cents(conn, valid_recipient_id, "Recipient")

            if sender_balance < valid_amount:
                raise ValueError(
                    f"Insufficient funds in {valid_sender_id!r}: "
                    f"balance {sender_balance} < transfer {valid_amount}"
                )

            new_sender_balance = sender_balance - valid_amount
            new_recipient_balance = recipient_balance + valid_amount

            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_sender_balance, valid_sender_id),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_recipient_balance, valid_recipient_id),
            )
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
                (valid_tx_id, valid_sender_id, valid_recipient_id, valid_amount),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"Transfer integrity error for tx_id {valid_tx_id!r}") from exc

    return TransferReceipt(
        tx_id=valid_tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=valid_amount,
    )
