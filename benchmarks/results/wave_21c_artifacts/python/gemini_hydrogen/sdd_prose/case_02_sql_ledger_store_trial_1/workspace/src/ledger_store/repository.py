import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_non_empty_id(value: str, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_int(value: int, field_name: str, *, min_value: int) -> int:
    """Ensure a monetary value is an exact integer (not bool or float) >= min_value."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact integer")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}")
    return value


def _fetch_balance(cursor: sqlite3.Cursor, account_id: str) -> int:
    """Fetch the exact integer cent balance for an existing account."""
    row = cursor.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account not found: {account_id!r}")
    return int(row[0])


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Create ledger tables idempotently using exact INTEGER columns and constraints."""
    with conn:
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
            CREATE TABLE IF NOT EXISTS ledger_transactions (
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
    """Create a new account with a unique non-empty ID and non-negative integer balance."""
    _validate_non_empty_id(account_id, "account_id")
    _validate_exact_int(initial_cents, "initial_cents", min_value=0)

    try:
        with conn:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"Account already exists: {account_id!r}") from exc

    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord:
    """Retrieve an existing account's exact integer cent balance."""
    _validate_non_empty_id(account_id, "account_id")
    balance_cents = _fetch_balance(conn.cursor(), account_id)
    return AccountRecord(account_id=account_id, balance_cents=balance_cents)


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
        raise ValueError("sender_id and recipient_id must be distinct")
    _validate_exact_int(amount_cents, "amount_cents", min_value=1)

    with conn:
        cursor = conn.cursor()
        sender_balance = _fetch_balance(cursor, sender_id)
        recipient_balance = _fetch_balance(cursor, recipient_id)

        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds for {sender_id!r}: balance {sender_balance} < {amount_cents}"
            )

        try:
            cursor.execute(
                """
                INSERT INTO ledger_transactions (tx_id, sender_id, recipient_id, amount_cents)
                VALUES (?, ?, ?, ?)
                """,
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate transaction ID: {tx_id!r}") from exc

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        cursor.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_sender_balance, sender_id),
        )
        cursor.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_recipient_balance, recipient_id),
        )

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
