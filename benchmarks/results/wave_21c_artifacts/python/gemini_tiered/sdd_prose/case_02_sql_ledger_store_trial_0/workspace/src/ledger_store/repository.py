from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_non_empty_id(value: object, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace-only string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: object, field_name: str, *, min_value: int) -> int:
    """Ensure a monetary value is an exact int (rejecting bool and float) within bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact integer")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {value}")
    return value


@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block atomically using BEGIN IMMEDIATE or a SAVEPOINT."""
    if conn.in_transaction:
        conn.execute("SAVEPOINT ledger_op")
        try:
            yield
        except BaseException:
            conn.execute("ROLLBACK TO SAVEPOINT ledger_op")
            conn.execute("RELEASE SAVEPOINT ledger_op")
            raise
        else:
            conn.execute("RELEASE SAVEPOINT ledger_op")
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
    """Idempotently initialize the SQLite accounts and transfers tables."""
    if not conn.in_transaction:
        conn.execute("PRAGMA foreign_keys = ON")

    with _atomic_transaction(conn):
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
                sender_id TEXT NOT NULL REFERENCES accounts(account_id),
                recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                CHECK (sender_id != recipient_id)
            )
            """
        )


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new ledger account with a non-negative exact integer cent balance."""
    valid_account_id = _validate_non_empty_id(account_id, "account_id")
    valid_initial_cents = _validate_exact_int(
        initial_cents, "initial_cents", min_value=0
    )
    record = AccountRecord(
        account_id=valid_account_id, balance_cents=valid_initial_cents
    )

    with _atomic_transaction(conn):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (valid_account_id, valid_initial_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"Account already exists: {valid_account_id!r}"
            ) from exc

    return record


def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord:
    """Retrieve an existing ledger account by account_id."""
    valid_account_id = _validate_non_empty_id(account_id, "account_id")
    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (valid_account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account not found: {valid_account_id!r}")
    return AccountRecord(account_id=row[0], balance_cents=row[1])


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer exact integer cents from sender to recipient."""
    valid_tx_id = _validate_non_empty_id(tx_id, "tx_id")
    valid_sender_id = _validate_non_empty_id(sender_id, "sender_id")
    valid_recipient_id = _validate_non_empty_id(recipient_id, "recipient_id")
    valid_amount = _validate_exact_int(amount_cents, "amount_cents", min_value=1)

    if valid_sender_id == valid_recipient_id:
        raise ValueError("Cannot transfer to the same account")

    with _atomic_transaction(conn):
        dup_row = conn.execute(
            "SELECT 1 FROM transfers WHERE tx_id = ?",
            (valid_tx_id,),
        ).fetchone()
        if dup_row is not None:
            raise ValueError(f"Duplicate transaction ID: {valid_tx_id!r}")

        sender_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (valid_sender_id,),
        ).fetchone()
        if sender_row is None:
            raise ValueError(f"Sender account not found: {valid_sender_id!r}")

        recipient_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (valid_recipient_id,),
        ).fetchone()
        if recipient_row is None:
            raise ValueError(f"Recipient account not found: {valid_recipient_id!r}")

        sender_balance: int = sender_row[0]
        recipient_balance: int = recipient_row[0]
        if sender_balance < valid_amount:
            raise ValueError(
                f"Insufficient funds in account {valid_sender_id!r}: "
                f"balance={sender_balance}, requested={valid_amount}"
            )

        new_sender_balance: int = sender_balance - valid_amount
        new_recipient_balance: int = recipient_balance + valid_amount

        debit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? "
            "WHERE account_id = ? AND balance_cents >= ?",
            (valid_amount, valid_sender_id, valid_amount),
        )
        if debit_cursor.rowcount != 1:
            raise ValueError(
                "Failed to debit sender account due to insufficient funds"
            )

        credit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
            (valid_amount, valid_recipient_id),
        )
        if credit_cursor.rowcount != 1:
            raise ValueError("Failed to credit recipient account")

        conn.execute(
            "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?, ?)",
            (valid_tx_id, valid_sender_id, valid_recipient_id, valid_amount),
        )

        return TransferReceipt(
            tx_id=valid_tx_id,
            sender_balance_cents=new_sender_balance,
            recipient_balance_cents=new_recipient_balance,
            amount_cents=valid_amount,
        )
