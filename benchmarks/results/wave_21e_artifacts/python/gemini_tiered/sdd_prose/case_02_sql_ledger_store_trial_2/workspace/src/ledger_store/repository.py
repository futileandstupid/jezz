import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_identifier(value: object, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_cents(value: object, field_name: str, *, min_value: int) -> int:
    """Ensure a monetary value is an exact integer (not bool or float) >= min_value."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{field_name} must be an exact integer")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {value}")
    return value


@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block atomically, using a savepoint if already inside a transaction."""
    if conn.in_transaction:
        savepoint = "ledger_store_tx"
        conn.execute(f"SAVEPOINT {savepoint}")
        try:
            yield
        except Exception:
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the accounts and transfers tables with integrity constraints."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT PRIMARY KEY CHECK (length(trim(account_id)) > 0),
            balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS transfers (
            tx_id TEXT PRIMARY KEY CHECK (length(trim(tx_id)) > 0),
            sender_id TEXT NOT NULL REFERENCES accounts(account_id),
            recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            CHECK (sender_id != recipient_id)
        )
        """
    )
    if conn.in_transaction:
        conn.commit()


def create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord:
    """Create a new ledger account with an exact non-negative integer cent balance."""
    validated_id = _validate_identifier(account_id, "account_id")
    validated_cents = _validate_cents(initial_cents, "initial_cents", min_value=0)

    with _atomic_transaction(conn):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (validated_id, validated_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Account already exists: {validated_id!r}") from exc

    return AccountRecord(account_id=validated_id, balance_cents=validated_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing account record by ID."""
    validated_id = _validate_identifier(account_id, "account_id")
    cursor = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (validated_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Account not found: {validated_id!r}")
    return AccountRecord(account_id=str(row[0]), balance_cents=int(row[1]))


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer exact integer cents between two distinct accounts."""
    validated_tx_id = _validate_identifier(tx_id, "tx_id")
    validated_sender_id = _validate_identifier(sender_id, "sender_id")
    validated_recipient_id = _validate_identifier(recipient_id, "recipient_id")
    validated_amount = _validate_cents(amount_cents, "amount_cents", min_value=1)

    if validated_sender_id == validated_recipient_id:
        raise ValueError(f"Self-transfer is not allowed for account {validated_sender_id!r}")

    with _atomic_transaction(conn):
        sender_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (validated_sender_id,),
        ).fetchone()
        if sender_row is None:
            raise ValueError(f"Sender account not found: {validated_sender_id!r}")

        recipient_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (validated_recipient_id,),
        ).fetchone()
        if recipient_row is None:
            raise ValueError(f"Recipient account not found: {validated_recipient_id!r}")

        sender_balance = int(sender_row[0])
        recipient_balance = int(recipient_row[0])

        if sender_balance < validated_amount:
            raise ValueError(
                f"Insufficient funds in account {validated_sender_id!r}: "
                f"balance {sender_balance} < amount {validated_amount}"
            )

        new_sender_balance = sender_balance - validated_amount
        new_recipient_balance = recipient_balance + validated_amount

        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
                (validated_tx_id, validated_sender_id, validated_recipient_id, validated_amount),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate transaction ID: {validated_tx_id!r}") from exc

        debit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ? AND balance_cents >= ?",
            (validated_amount, validated_sender_id, validated_amount),
        )
        if debit_cursor.rowcount != 1:
            raise ValueError(f"Failed to debit sender account {validated_sender_id!r}")

        credit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
            (validated_amount, validated_recipient_id),
        )
        if credit_cursor.rowcount != 1:
            raise ValueError(f"Failed to credit recipient account {validated_recipient_id!r}")

    return TransferReceipt(
        tx_id=validated_tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=validated_amount,
    )
