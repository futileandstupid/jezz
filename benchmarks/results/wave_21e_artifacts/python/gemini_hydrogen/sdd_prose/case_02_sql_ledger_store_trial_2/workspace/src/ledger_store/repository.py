from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_connection(conn: sqlite3.Connection) -> None:
    """Ensure the provided database connection is a sqlite3.Connection."""
    if not isinstance(conn, sqlite3.Connection):
        raise ValueError("conn must be an instance of sqlite3.Connection")


def _validate_identifier(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: int, field_name: str) -> int:
    """Validate that a monetary quantity is an exact int (rejecting bool and float)."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{field_name} must be an exact int")
    return value


@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block atomically using SAVEPOINT when nested or BEGIN IMMEDIATE otherwise."""
    use_savepoint = conn.in_transaction
    if use_savepoint:
        conn.execute("SAVEPOINT ledger_op")
    else:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except Exception:
        if use_savepoint:
            conn.execute("ROLLBACK TO SAVEPOINT ledger_op")
            conn.execute("RELEASE SAVEPOINT ledger_op")
        else:
            conn.rollback()
        raise
    else:
        if use_savepoint:
            conn.execute("RELEASE SAVEPOINT ledger_op")
        else:
            conn.commit()


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the SQLite ledger schema with integrity constraints."""
    _validate_connection(conn)
    conn.execute("PRAGMA foreign_keys = ON;")
    with _atomic_transaction(conn):
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                account_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(account_id)) > 0),
                balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transfers (
                tx_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(tx_id)) > 0),
                sender_id TEXT NOT NULL REFERENCES accounts(account_id),
                recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                CHECK (sender_id <> recipient_id)
            )
            """
        )


def create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord:
    """Create a new ledger account with an exact non-negative integer cent balance."""
    _validate_connection(conn)
    validated_id = _validate_identifier(account_id, "account_id")
    validated_cents = _validate_exact_int(initial_cents, "initial_cents")
    if validated_cents < 0:
        raise ValueError("initial_cents must be >= 0")

    with _atomic_transaction(conn):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (validated_id, validated_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Account '{validated_id}' already exists") from exc

    return AccountRecord(account_id=validated_id, balance_cents=validated_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Fetch an existing ledger account by identifier."""
    _validate_connection(conn)
    validated_id = _validate_identifier(account_id, "account_id")

    cursor = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (validated_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Account '{validated_id}' not found")

    return AccountRecord(account_id=row[0], balance_cents=row[1])


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer an exact positive integer cent amount between two distinct accounts."""
    _validate_connection(conn)
    validated_tx_id = _validate_identifier(tx_id, "tx_id")
    validated_sender_id = _validate_identifier(sender_id, "sender_id")
    validated_recipient_id = _validate_identifier(recipient_id, "recipient_id")
    if validated_sender_id == validated_recipient_id:
        raise ValueError("Self-transfers are not permitted")

    validated_amount = _validate_exact_int(amount_cents, "amount_cents")
    if validated_amount <= 0:
        raise ValueError("amount_cents must be > 0")

    with _atomic_transaction(conn):
        sender_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (validated_sender_id,),
        ).fetchone()
        if sender_row is None:
            raise ValueError(f"Sender account '{validated_sender_id}' not found")

        recipient_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (validated_recipient_id,),
        ).fetchone()
        if recipient_row is None:
            raise ValueError(f"Recipient account '{validated_recipient_id}' not found")

        sender_balance = _validate_exact_int(sender_row[0], "sender_balance")
        recipient_balance = _validate_exact_int(recipient_row[0], "recipient_balance")

        if sender_balance < validated_amount:
            raise ValueError(
                f"Insufficient funds in '{validated_sender_id}': "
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
            raise ValueError(f"Duplicate or invalid transfer '{validated_tx_id}'") from exc

        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_sender_balance, validated_sender_id),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_recipient_balance, validated_recipient_id),
        )

    return TransferReceipt(
        tx_id=validated_tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=validated_amount,
    )
