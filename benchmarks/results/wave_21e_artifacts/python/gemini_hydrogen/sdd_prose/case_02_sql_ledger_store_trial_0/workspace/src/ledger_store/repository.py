"""SQLite repository operations for the exact-cent ledger."""

import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_identifier(value: str, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: int, field_name: str, *, min_value: int) -> int:
    """Ensure a monetary value is an exact integer (not bool/float) >= min_value."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact integer")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}")
    return value


def _fetch_account_balance(conn: sqlite3.Connection, account_id: str) -> int:
    """Fetch the current cent balance for an existing account."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account '{account_id}' does not exist")
    return int(row[0])


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the accounts and transfers tables with constraints."""
    conn.execute("PRAGMA foreign_keys = ON;")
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
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)
        )
        """
    )
    if conn.in_transaction:
        conn.commit()


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new account with a non-negative exact integer cent balance."""
    account_id = _validate_identifier(account_id, "account_id")
    initial_cents = _validate_exact_int(initial_cents, "initial_cents", min_value=0)

    try:
        conn.execute(
            "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
            (account_id, initial_cents),
        )
        if conn.in_transaction:
            conn.commit()
    except sqlite3.IntegrityError as exc:
        if conn.in_transaction:
            conn.rollback()
        raise ValueError(f"Account '{account_id}' already exists") from exc

    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing account's current balance."""
    account_id = _validate_identifier(account_id, "account_id")
    balance_cents = _fetch_account_balance(conn, account_id)
    return AccountRecord(account_id=account_id, balance_cents=balance_cents)


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer exact integer cents between two distinct accounts."""
    tx_id = _validate_identifier(tx_id, "tx_id")
    sender_id = _validate_identifier(sender_id, "sender_id")
    recipient_id = _validate_identifier(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError("Cannot transfer to the same account")
    amount_cents = _validate_exact_int(amount_cents, "amount_cents", min_value=1)

    managed_tx = not conn.in_transaction
    if managed_tx:
        conn.execute("BEGIN IMMEDIATE")
    else:
        conn.execute("SAVEPOINT transfer_sp")

    try:
        existing_tx = conn.execute(
            "SELECT 1 FROM transfers WHERE tx_id = ?",
            (tx_id,),
        ).fetchone()
        if existing_tx is not None:
            raise ValueError(f"Transaction '{tx_id}' already exists")

        sender_balance = _fetch_account_balance(conn, sender_id)
        recipient_balance = _fetch_account_balance(conn, recipient_id)

        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds in '{sender_id}': "
                f"balance {sender_balance} < {amount_cents}"
            )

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
            "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?, ?)",
            (tx_id, sender_id, recipient_id, amount_cents),
        )

        if managed_tx:
            conn.commit()
        else:
            conn.execute("RELEASE SAVEPOINT transfer_sp")
    except sqlite3.IntegrityError as exc:
        if managed_tx:
            conn.rollback()
        else:
            conn.execute("ROLLBACK TO SAVEPOINT transfer_sp")
            conn.execute("RELEASE SAVEPOINT transfer_sp")
        raise ValueError(f"Transfer failed integrity check: {exc}") from exc
    except Exception:
        if managed_tx:
            conn.rollback()
        else:
            conn.execute("ROLLBACK TO SAVEPOINT transfer_sp")
            conn.execute("RELEASE SAVEPOINT transfer_sp")
        raise

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
