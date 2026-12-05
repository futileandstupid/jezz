import contextlib
import sqlite3
from collections.abc import Iterator

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_identifier(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int:
    """Validate that a monetary cent amount is a strict int within allowed bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer")
    if allow_zero:
        if value < 0:
            raise ValueError(f"{field_name} must be non-negative")
    elif value <= 0:
        raise ValueError(f"{field_name} must be positive")
    return value


@contextlib.contextmanager
def _atomic(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute statements atomically using a connection transaction or savepoint."""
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
        with conn:
            yield


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the SQLite ledger schema with integrity constraints."""
    conn.execute("PRAGMA foreign_keys = ON")
    with _atomic(conn):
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
                CHECK (sender_id <> recipient_id),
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
    """Create a new account with a non-negative integer cent balance."""
    account_id = _validate_identifier(account_id, "account_id")
    initial_cents = _validate_cents(initial_cents, "initial_cents", allow_zero=True)

    with _atomic(conn):
        try:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Account '{account_id}' already exists") from exc

    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord:
    """Retrieve an existing account by its identifier."""
    account_id = _validate_identifier(account_id, "account_id")
    cursor = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Account '{account_id}' not found")
    return AccountRecord(account_id=row[0], balance_cents=row[1])


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer integer cents between two distinct accounts."""
    tx_id = _validate_identifier(tx_id, "tx_id")
    sender_id = _validate_identifier(sender_id, "sender_id")
    recipient_id = _validate_identifier(recipient_id, "recipient_id")
    amount_cents = _validate_cents(amount_cents, "amount_cents", allow_zero=False)

    if sender_id == recipient_id:
        raise ValueError("sender_id and recipient_id must be distinct")

    with _atomic(conn):
        dup_row = conn.execute(
            "SELECT 1 FROM transfers WHERE tx_id = ?",
            (tx_id,),
        ).fetchone()
        if dup_row is not None:
            raise ValueError(f"Transfer '{tx_id}' already exists")

        sender_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (sender_id,),
        ).fetchone()
        if sender_row is None:
            raise ValueError(f"Sender account '{sender_id}' not found")

        recipient_row = conn.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?",
            (recipient_id,),
        ).fetchone()
        if recipient_row is None:
            raise ValueError(f"Recipient account '{recipient_id}' not found")

        sender_balance: int = sender_row[0]
        recipient_balance: int = recipient_row[0]
        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds in account '{sender_id}': "
                f"balance {sender_balance} < {amount_cents}"
            )

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        debit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? "
            "WHERE account_id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        )
        if debit_cursor.rowcount != 1:
            raise ValueError(f"Failed to debit account '{sender_id}'")

        credit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
            (amount_cents, recipient_id),
        )
        if credit_cursor.rowcount != 1:
            raise ValueError(f"Failed to credit account '{recipient_id}'")

        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
                "VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"Transfer '{tx_id}' violated ledger integrity constraints"
            ) from exc

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
