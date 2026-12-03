"""SQLite persistence and atomic ledger operations."""

from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_non_empty_id(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_cent_amount(value: int, field_name: str, *, allow_zero: bool) -> int:
    """Validate that a monetary cent amount is an exact int (never bool or float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer")
    if allow_zero:
        if value < 0:
            raise ValueError(f"{field_name} must be non-negative")
    elif value <= 0:
        raise ValueError(f"{field_name} must be positive")
    return value


@contextmanager
def _ledger_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block atomically using BEGIN IMMEDIATE or a nested SAVEPOINT."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
    else:
        conn.execute("SAVEPOINT ledger_op")
        try:
            yield
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT ledger_op")
            conn.execute("RELEASE SAVEPOINT ledger_op")
            raise
        else:
            conn.execute("RELEASE SAVEPOINT ledger_op")


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the SQLite ledger schema with foreign keys enabled."""
    conn.execute("PRAGMA foreign_keys = ON")
    with _ledger_transaction(conn):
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
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (sender_id) REFERENCES accounts (account_id),
                FOREIGN KEY (recipient_id) REFERENCES accounts (account_id),
                CHECK (sender_id <> recipient_id)
            )
            """
        )


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new ledger account with a non-negative integer cent balance."""
    _validate_non_empty_id(account_id, "account_id")
    _validate_cent_amount(initial_cents, "initial_cents", allow_zero=True)

    with _ledger_transaction(conn):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Account {account_id!r} already exists") from exc

    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord:
    """Retrieve an existing ledger account by its identifier."""
    _validate_non_empty_id(account_id, "account_id")
    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account {account_id!r} does not exist")
    return AccountRecord(account_id=row[0], balance_cents=row[1])


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer positive integer cents between two distinct accounts."""
    _validate_non_empty_id(tx_id, "tx_id")
    _validate_non_empty_id(sender_id, "sender_id")
    _validate_non_empty_id(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError("sender_id and recipient_id must be distinct")
    _validate_cent_amount(amount_cents, "amount_cents", allow_zero=False)

    with _ledger_transaction(conn):
        existing_tx = conn.execute(
            "SELECT 1 FROM transfers WHERE tx_id = ?",
            (tx_id,),
        ).fetchone()
        if existing_tx is not None:
            raise ValueError(f"Duplicate transaction id {tx_id!r}")

        rows = conn.execute(
            "SELECT account_id, balance_cents FROM accounts WHERE account_id IN (?, ?)",
            (sender_id, recipient_id),
        ).fetchall()
        balances: dict[str, int] = {row[0]: row[1] for row in rows}

        if sender_id not in balances:
            raise ValueError(f"Sender account {sender_id!r} does not exist")
        if recipient_id not in balances:
            raise ValueError(f"Recipient account {recipient_id!r} does not exist")

        sender_balance = balances[sender_id]
        recipient_balance = balances[recipient_id]
        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds in {sender_id!r}: "
                f"balance={sender_balance}, requested={amount_cents}"
            )

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        try:
            debit_cursor = conn.execute(
                "UPDATE accounts SET balance_cents = balance_cents - ? "
                "WHERE account_id = ? AND balance_cents >= ?",
                (amount_cents, sender_id, amount_cents),
            )
            if debit_cursor.rowcount != 1:
                raise ValueError("Failed to debit sender account")

            credit_cursor = conn.execute(
                "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
                (amount_cents, recipient_id),
            )
            if credit_cursor.rowcount != 1:
                raise ValueError("Failed to credit recipient account")

            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
                "VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Transfer {tx_id!r} failed: {exc}") from exc

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
