from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt

_ACCOUNTS_DDL = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY CHECK (length(trim(account_id)) > 0),
    balance_cents INTEGER NOT NULL CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
);
"""

_TRANSFERS_DDL = """
CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY CHECK (length(trim(tx_id)) > 0),
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    CHECK (sender_id != recipient_id)
);
"""


@contextmanager
def _atomic_savepoint(conn: sqlite3.Connection, name: str = "ledger_op") -> Iterator[None]:
    """Execute a block inside a SQLite SAVEPOINT, rolling back completely on any error."""
    conn.execute(f"SAVEPOINT {name}")
    try:
        yield
    except BaseException:
        conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
        conn.execute(f"RELEASE SAVEPOINT {name}")
        raise
    else:
        conn.execute(f"RELEASE SAVEPOINT {name}")


def _validate_non_empty_id(value: str, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: int, field_name: str, *, min_value: int) -> int:
    """Ensure a monetary amount is an exact int (not bool/float) meeting min_value."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{field_name} must be an exact int")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}")
    return value


def _fetch_balance(conn: sqlite3.Connection, account_id: str, role: str) -> int:
    """Fetch the current integer cent balance for an existing account or raise ValueError."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"{role} account not found: {account_id!r}")
    return int(row[0])


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the SQLite accounts and transfers schema."""
    if not conn.in_transaction:
        conn.execute("PRAGMA foreign_keys = ON")
    with _atomic_savepoint(conn, "ledger_init_schema"):
        conn.execute(_ACCOUNTS_DDL)
        conn.execute(_TRANSFERS_DDL)


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new ledger account with an exact non-negative integer cent balance."""
    _validate_non_empty_id(account_id, "account_id")
    _validate_exact_int(initial_cents, "initial_cents", min_value=0)
    with _atomic_savepoint(conn, "ledger_create_account"):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Account already exists: {account_id!r}") from exc
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord:
    """Fetch an existing ledger account by account_id or raise ValueError."""
    _validate_non_empty_id(account_id, "account_id")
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
    """Atomically transfer exact integer cents between two distinct accounts."""
    _validate_non_empty_id(tx_id, "tx_id")
    _validate_non_empty_id(sender_id, "sender_id")
    _validate_non_empty_id(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError("Self-transfer is not allowed")
    _validate_exact_int(amount_cents, "amount_cents", min_value=1)

    with _atomic_savepoint(conn, "ledger_transfer_cents"):
        existing_tx = conn.execute(
            "SELECT 1 FROM transfers WHERE tx_id = ?",
            (tx_id,),
        ).fetchone()
        if existing_tx is not None:
            raise ValueError(f"Duplicate transfer tx_id: {tx_id!r}")

        sender_balance = _fetch_balance(conn, sender_id, "Sender")
        recipient_balance = _fetch_balance(conn, recipient_id, "Recipient")

        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds for account {sender_id!r}: "
                f"balance={sender_balance}, requested={amount_cents}"
            )

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"Transfer rejected by integrity constraint for tx_id={tx_id!r}"
            ) from exc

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
