from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt

_CREATE_ACCOUNTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY NOT NULL,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
)
"""

_CREATE_TRANSFERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY NOT NULL,
    sender_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts(account_id),
    CHECK (sender_id <> recipient_id)
)
"""


def _validate_identifier(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty, non-whitespace string")
    return value


def _validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int:
    """Validate that a monetary cent amount is an exact integer within allowed bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer")
    if allow_zero and value < 0:
        raise ValueError(f"{field_name} must be non-negative, got {value}")
    if not allow_zero and value <= 0:
        raise ValueError(f"{field_name} must be positive, got {value}")
    return value


@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block atomically, rolling back on any exception."""
    if conn.in_transaction:
        conn.execute("SAVEPOINT ledger_tx")
        try:
            yield
        except BaseException:
            conn.execute("ROLLBACK TO SAVEPOINT ledger_tx")
            conn.execute("RELEASE SAVEPOINT ledger_tx")
            raise
        else:
            conn.execute("RELEASE SAVEPOINT ledger_tx")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the SQLite ledger schema with foreign keys enabled."""
    conn.execute("PRAGMA foreign_keys = ON")
    with _atomic_transaction(conn):
        conn.execute(_CREATE_ACCOUNTS_TABLE_SQL)
        conn.execute(_CREATE_TRANSFERS_TABLE_SQL)


def create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord:
    """Create a new ledger account with an exact non-negative integer cent balance."""
    _validate_identifier(account_id, "account_id")
    _validate_cents(initial_cents, "initial_cents", allow_zero=True)

    with _atomic_transaction(conn):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Account '{account_id}' already exists") from exc

    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing ledger account by its identifier."""
    _validate_identifier(account_id, "account_id")

    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account '{account_id}' does not exist")

    return AccountRecord(account_id=str(row[0]), balance_cents=int(row[1]))


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer exact integer cents from sender to recipient."""
    _validate_identifier(tx_id, "tx_id")
    _validate_identifier(sender_id, "sender_id")
    _validate_identifier(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError(f"Cannot transfer from account '{sender_id}' to itself")
    _validate_cents(amount_cents, "amount_cents", allow_zero=False)

    with _atomic_transaction(conn):
        sender_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (sender_id,),
        ).fetchone()
        if sender_row is None:
            raise ValueError(f"Sender account '{sender_id}' does not exist")

        recipient_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (recipient_id,),
        ).fetchone()
        if recipient_row is None:
            raise ValueError(f"Recipient account '{recipient_id}' does not exist")

        sender_balance = int(sender_row[0])
        recipient_balance = int(recipient_row[0])

        if amount_cents > sender_balance:
            raise ValueError(
                f"Insufficient funds in account '{sender_id}': "
                f"balance {sender_balance} < amount {amount_cents}"
            )

        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
                "VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Transaction '{tx_id}' already exists") from exc

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_sender_balance, sender_id),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_recipient_balance, recipient_id),
        )

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
