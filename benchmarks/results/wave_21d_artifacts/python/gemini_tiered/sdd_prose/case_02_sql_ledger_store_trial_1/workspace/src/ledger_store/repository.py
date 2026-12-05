from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_identifier(value: str, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: int, field_name: str) -> int:
    """Ensure a monetary value is an exact Python int, rejecting bool and float."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact integer")
    return value


@contextmanager
def _atomic_savepoint(conn: sqlite3.Connection, name: str) -> Iterator[None]:
    """Execute a block within a named SQLite savepoint, rolling back on any error."""
    conn.execute(f"SAVEPOINT {name}")
    try:
        yield
    except Exception:
        conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
        conn.execute(f"RELEASE SAVEPOINT {name}")
        raise
    else:
        conn.execute(f"RELEASE SAVEPOINT {name}")


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the SQLite ledger schema with integrity constraints."""
    conn.execute("PRAGMA foreign_keys = ON")
    with _atomic_savepoint(conn, "ledger_init_schema"):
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
                CHECK (sender_id != recipient_id)
            )
            """
        )


def create_account(
    conn: sqlite3.Connection, account_id: str, initial_cents: int
) -> AccountRecord:
    """Create a new ledger account with a non-negative exact integer cent balance."""
    validated_id = _validate_identifier(account_id, "account_id")
    validated_cents = _validate_exact_int(initial_cents, "initial_cents")
    if validated_cents < 0:
        raise ValueError("initial_cents must be >= 0")

    with _atomic_savepoint(conn, "ledger_create_account"):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (validated_id, validated_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Account already exists: {validated_id}") from exc

    return AccountRecord(account_id=validated_id, balance_cents=validated_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing ledger account by account_id."""
    validated_id = _validate_identifier(account_id, "account_id")
    cursor = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (validated_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Account not found: {validated_id}")
    return AccountRecord(account_id=str(row[0]), balance_cents=int(row[1]))


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer an exact positive integer cent amount between two accounts."""
    validated_tx_id = _validate_identifier(tx_id, "tx_id")
    validated_sender = _validate_identifier(sender_id, "sender_id")
    validated_recipient = _validate_identifier(recipient_id, "recipient_id")

    if validated_sender == validated_recipient:
        raise ValueError("Cannot transfer to the same account")

    validated_amount = _validate_exact_int(amount_cents, "amount_cents")
    if validated_amount <= 0:
        raise ValueError("amount_cents must be > 0")

    with _atomic_savepoint(conn, "ledger_transfer_cents"):
        try:
            dup_row = conn.execute(
                "SELECT 1 FROM transfers WHERE tx_id = ?",
                (validated_tx_id,),
            ).fetchone()
            if dup_row is not None:
                raise ValueError(f"Duplicate transaction ID: {validated_tx_id}")

            sender_row = conn.execute(
                "SELECT balance_cents FROM accounts WHERE account_id = ?",
                (validated_sender,),
            ).fetchone()
            if sender_row is None:
                raise ValueError(f"Sender account not found: {validated_sender}")

            recipient_row = conn.execute(
                "SELECT balance_cents FROM accounts WHERE account_id = ?",
                (validated_recipient,),
            ).fetchone()
            if recipient_row is None:
                raise ValueError(f"Recipient account not found: {validated_recipient}")

            sender_balance = int(sender_row[0])
            recipient_balance = int(recipient_row[0])

            if validated_amount > sender_balance:
                raise ValueError(
                    f"Insufficient funds in account '{validated_sender}': "
                    f"balance={sender_balance}, requested={validated_amount}"
                )

            new_sender_balance = sender_balance - validated_amount
            new_recipient_balance = recipient_balance + validated_amount

            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_sender_balance, validated_sender),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_recipient_balance, validated_recipient),
            )
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
                (validated_tx_id, validated_sender, validated_recipient, validated_amount),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"Transfer integrity violation for tx_id '{validated_tx_id}': {exc}"
            ) from exc

    return TransferReceipt(
        tx_id=validated_tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=validated_amount,
    )
