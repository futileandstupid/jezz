"""SQLite persistence and atomic cent-transfer operations for ledger_store."""

import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_identifier(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_cents(value: int, field_name: str, *, min_value: int) -> int:
    """Validate that a monetary amount is an exact int (no bool/float) >= min_value."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact int, got {type(value).__name__}")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {value}")
    return value


def _fetch_balance(conn: sqlite3.Connection, account_id: str, role: str) -> int:
    """Fetch an existing account's cent balance or raise ValueError if missing."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown {role} account: {account_id!r}")
    return int(row[0])


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the accounts and transfers tables."""
    try:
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
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new account with a non-negative exact integer cent balance."""
    _validate_identifier(account_id, "account_id")
    _validate_exact_cents(initial_cents, "initial_cents", min_value=0)

    try:
        conn.execute(
            "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
            (account_id, initial_cents),
        )
        record = AccountRecord(account_id=account_id, balance_cents=initial_cents)
        conn.commit()
        return record
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise ValueError(f"Account already exists: {account_id!r}") from exc
    except Exception:
        conn.rollback()
        raise


def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord:
    """Retrieve an existing account record by account_id."""
    _validate_identifier(account_id, "account_id")

    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account not found: {account_id!r}")
    return AccountRecord(account_id=row[0], balance_cents=row[1])


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer positive integer cents between two distinct accounts."""
    _validate_identifier(tx_id, "tx_id")
    _validate_identifier(sender_id, "sender_id")
    _validate_identifier(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError("sender_id and recipient_id must be distinct")
    _validate_exact_cents(amount_cents, "amount_cents", min_value=1)

    try:
        sender_balance = _fetch_balance(conn, sender_id, "sender")
        recipient_balance = _fetch_balance(conn, recipient_id, "recipient")

        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds for account {sender_id!r}: "
                f"balance={sender_balance}, requested={amount_cents}"
            )

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        try:
            conn.execute(
                """
                INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents)
                VALUES (?, ?, ?, ?)
                """,
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ValueError(f"Duplicate transaction id: {tx_id!r}") from exc

        debit_cursor = conn.execute(
            """
            UPDATE accounts
            SET balance_cents = balance_cents - ?
            WHERE account_id = ? AND balance_cents >= ?
            """,
            (amount_cents, sender_id, amount_cents),
        )
        if debit_cursor.rowcount != 1:
            raise ValueError(f"Failed to debit sender account {sender_id!r}")

        credit_cursor = conn.execute(
            """
            UPDATE accounts
            SET balance_cents = balance_cents + ?
            WHERE account_id = ?
            """,
            (amount_cents, recipient_id),
        )
        if credit_cursor.rowcount != 1:
            raise ValueError(f"Failed to credit recipient account {recipient_id!r}")

        receipt = TransferReceipt(
            tx_id=tx_id,
            sender_balance_cents=new_sender_balance,
            recipient_balance_cents=new_recipient_balance,
            amount_cents=amount_cents,
        )
        conn.commit()
        return receipt
    except Exception:
        conn.rollback()
        raise
