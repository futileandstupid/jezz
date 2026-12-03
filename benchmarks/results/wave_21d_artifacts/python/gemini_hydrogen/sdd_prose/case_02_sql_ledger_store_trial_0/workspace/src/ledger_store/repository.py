from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _require_non_empty_id(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_exact_int(value: int, field_name: str, *, min_value: int) -> int:
    """Validate that a monetary cent value is an exact int >= min_value (rejecting bool/float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact int")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {value}")
    return value


@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block atomically using BEGIN IMMEDIATE or a SAVEPOINT."""
    if conn.in_transaction:
        savepoint = "_ledger_tx_sp"
        conn.execute(f"SAVEPOINT {savepoint}")
        try:
            yield
        except Exception:
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            conn.rollback()
            raise
        conn.commit()


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the accounts and transfers tables."""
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
                sender_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
                FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
            )
            """
        )


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new account with a validated non-negative integer-cent balance."""
    valid_id = _require_non_empty_id(account_id, "account_id")
    valid_cents = _require_exact_int(initial_cents, "initial_cents", min_value=0)

    try:
        with _atomic_transaction(conn):
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (valid_id, valid_cents),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"Account already exists: {valid_id}") from exc

    return AccountRecord(account_id=valid_id, balance_cents=valid_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing account record by account_id."""
    valid_id = _require_non_empty_id(account_id, "account_id")
    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (valid_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account not found: {valid_id}")
    return AccountRecord(account_id=str(row[0]), balance_cents=int(row[1]))


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer positive integer cents between two distinct accounts."""
    valid_tx_id = _require_non_empty_id(tx_id, "tx_id")
    valid_sender_id = _require_non_empty_id(sender_id, "sender_id")
    valid_recipient_id = _require_non_empty_id(recipient_id, "recipient_id")
    if valid_sender_id == valid_recipient_id:
        raise ValueError("sender_id and recipient_id must be distinct")
    valid_amount = _require_exact_int(amount_cents, "amount_cents", min_value=1)

    with _atomic_transaction(conn):
        sender_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (valid_sender_id,),
        ).fetchone()
        if sender_row is None:
            raise ValueError(f"Sender account not found: {valid_sender_id}")

        recipient_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (valid_recipient_id,),
        ).fetchone()
        if recipient_row is None:
            raise ValueError(f"Recipient account not found: {valid_recipient_id}")

        sender_balance = int(sender_row[0])
        recipient_balance = int(recipient_row[0])
        if sender_balance < valid_amount:
            raise ValueError("Insufficient funds for transfer")

        new_sender_balance = sender_balance - valid_amount
        new_recipient_balance = recipient_balance + valid_amount

        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
                (valid_tx_id, valid_sender_id, valid_recipient_id, valid_amount),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate transaction ID: {valid_tx_id}") from exc

        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_sender_balance, valid_sender_id),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_recipient_balance, valid_recipient_id),
        )

    return TransferReceipt(
        tx_id=valid_tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=valid_amount,
    )
