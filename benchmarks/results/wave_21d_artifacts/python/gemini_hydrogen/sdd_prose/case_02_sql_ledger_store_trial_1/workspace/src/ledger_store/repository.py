import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_connection(conn: sqlite3.Connection) -> None:
    """Ensure the provided object is a sqlite3.Connection."""
    if not isinstance(conn, sqlite3.Connection):
        raise ValueError("conn must be a sqlite3.Connection")


def _validate_non_empty_id(value: str, field_name: str) -> str:
    """Ensure an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_int_cents(value: int, field_name: str, *, min_value: int) -> int:
    """Ensure a cent amount is an exact int (not bool or float) meeting min_value."""
    if type(value) is not int or value < min_value:
        raise ValueError(f"{field_name} must be an integer >= {min_value}")
    return value


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the accounts and transfers tables on conn."""
    _validate_connection(conn)
    conn.execute("PRAGMA foreign_keys = ON;")
    with conn:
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
                FOREIGN KEY (sender_id) REFERENCES accounts (account_id),
                FOREIGN KEY (recipient_id) REFERENCES accounts (account_id),
                CHECK (sender_id != recipient_id)
            );
            """
        )


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new ledger account with an exact non-negative cent balance."""
    _validate_connection(conn)
    _validate_non_empty_id(account_id, "account_id")
    _validate_int_cents(initial_cents, "initial_cents", min_value=0)

    try:
        with conn:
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
    """Retrieve an existing ledger account by its identifier."""
    _validate_connection(conn)
    _validate_non_empty_id(account_id, "account_id")

    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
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
    """Atomically transfer an exact positive cent amount between two accounts."""
    _validate_connection(conn)
    _validate_non_empty_id(tx_id, "tx_id")
    _validate_non_empty_id(sender_id, "sender_id")
    _validate_non_empty_id(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError("sender_id and recipient_id must be distinct")
    _validate_int_cents(amount_cents, "amount_cents", min_value=1)

    try:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")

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
            raise ValueError("Insufficient funds for transfer")

        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate transaction id '{tx_id}'") from exc

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        debit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ? AND balance_cents >= ?",
            (new_sender_balance, sender_id, amount_cents),
        )
        if debit_cursor.rowcount != 1:
            raise ValueError("Failed to debit sender account atomically")

        credit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_recipient_balance, recipient_id),
        )
        if credit_cursor.rowcount != 1:
            raise ValueError("Failed to credit recipient account atomically")

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
