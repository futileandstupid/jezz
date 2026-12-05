"""SQLite repository implementing atomic cent-level ledger operations."""

import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_non_empty_id(value: str, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: int, field_name: str) -> int:
    """Ensure a monetary cent value is an exact int (rejecting bool and float)."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{field_name} must be an exact integer")
    return value


def _fetch_balance_cents(conn: sqlite3.Connection, account_id: str, role: str) -> int:
    """Fetch an account's exact integer balance or raise ValueError if missing."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"{role} account '{account_id}' does not exist")
    return int(row[0])


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the accounts and transfers tables."""
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT PRIMARY KEY,
            balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS transfers (
            tx_id TEXT PRIMARY KEY,
            sender_id TEXT NOT NULL,
            recipient_id TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            CHECK (sender_id != recipient_id),
            FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
            FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
        );
        """
    )
    conn.commit()


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new account with a non-negative integer cent balance."""
    _validate_non_empty_id(account_id, "account_id")
    _validate_exact_int(initial_cents, "initial_cents")
    if initial_cents < 0:
        raise ValueError("initial_cents must be >= 0")

    try:
        conn.execute(
            "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
            (account_id, initial_cents),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise ValueError(f"Account '{account_id}' already exists") from exc

    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing account by its identifier."""
    _validate_non_empty_id(account_id, "account_id")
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
    """Atomically transfer a positive integer cent amount between two distinct accounts."""
    _validate_non_empty_id(tx_id, "tx_id")
    _validate_non_empty_id(sender_id, "sender_id")
    _validate_non_empty_id(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError("sender_id and recipient_id must be distinct")

    _validate_exact_int(amount_cents, "amount_cents")
    if amount_cents <= 0:
        raise ValueError("amount_cents must be > 0")

    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")

    try:
        existing_tx = conn.execute(
            "SELECT 1 FROM transfers WHERE tx_id = ?",
            (tx_id,),
        ).fetchone()
        if existing_tx is not None:
            raise ValueError(f"Transfer '{tx_id}' already exists")

        sender_balance = _fetch_balance_cents(conn, sender_id, "Sender")
        recipient_balance = _fetch_balance_cents(conn, recipient_id, "Recipient")

        if sender_balance < amount_cents:
            raise ValueError(f"Insufficient funds in account '{sender_id}'")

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
        conn.execute(
            """
            INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents)
            VALUES (?, ?, ?, ?)
            """,
            (tx_id, sender_id, recipient_id, amount_cents),
        )
        conn.commit()
    except ValueError:
        conn.rollback()
        raise
    except sqlite3.Error as exc:
        conn.rollback()
        raise ValueError(f"Transfer '{tx_id}' failed: {exc}") from exc

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
