import sqlite3

from ledger_store.contracts import AccountRecord, TransferReceipt


def _validate_identifier(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string without altering it."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int:
    """Validate that a monetary value is an exact integer within allowed bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact integer (not bool or float)")
    if allow_zero:
        if value < 0:
            raise ValueError(f"{field_name} must be >= 0")
    elif value <= 0:
        raise ValueError(f"{field_name} must be > 0")
    return value


def _rollback_savepoint(
    conn: sqlite3.Connection,
    savepoint_name: str,
    started_tx: bool,
) -> None:
    """Roll back to and release a SQLite savepoint, plus outer transaction if started here."""
    conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name}")
    conn.execute(f"RELEASE SAVEPOINT {savepoint_name}")
    if started_tx and conn.in_transaction:
        conn.rollback()


def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Idempotently initialize the SQLite ledger schema with integrity constraints."""
    conn.execute("PRAGMA foreign_keys = ON")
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
    conn.commit()


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord:
    """Create a new ledger account with an exact non-negative integer cent balance."""
    _validate_identifier(account_id, "account_id")
    _validate_cents(initial_cents, "initial_cents", allow_zero=True)

    started_tx = not conn.in_transaction
    savepoint = "ledger_create_account"
    conn.execute(f"SAVEPOINT {savepoint}")
    try:
        conn.execute(
            "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
            (account_id, initial_cents),
        )
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        if started_tx and conn.in_transaction:
            conn.commit()
    except sqlite3.IntegrityError as exc:
        _rollback_savepoint(conn, savepoint, started_tx)
        raise ValueError(f"Account already exists: {account_id}") from exc
    except Exception:
        _rollback_savepoint(conn, savepoint, started_tx)
        raise

    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord:
    """Retrieve an existing ledger account by its exact account_id."""
    _validate_identifier(account_id, "account_id")
    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Account not found: {account_id}")
    return AccountRecord(account_id=row[0], balance_cents=row[1])


def _fetch_balance(conn: sqlite3.Connection, account_id: str, role: str) -> int:
    """Fetch an account's current integer cent balance or raise ValueError if missing."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"{role} account not found: {account_id}")
    return int(row[0])


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt:
    """Atomically transfer exact integer cents between two distinct accounts."""
    _validate_identifier(tx_id, "tx_id")
    _validate_identifier(sender_id, "sender_id")
    _validate_identifier(recipient_id, "recipient_id")
    if sender_id == recipient_id:
        raise ValueError("Sender and recipient accounts must be distinct")
    _validate_cents(amount_cents, "amount_cents", allow_zero=False)

    started_tx = not conn.in_transaction
    savepoint = "ledger_transfer"
    conn.execute(f"SAVEPOINT {savepoint}")
    try:
        sender_balance = _fetch_balance(conn, sender_id, "Sender")
        recipient_balance = _fetch_balance(conn, recipient_id, "Recipient")

        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds in account {sender_id}: "
                f"balance {sender_balance} < {amount_cents}"
            )

        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
                "VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate transaction ID: {tx_id}") from exc

        debit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? "
            "WHERE account_id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        )
        if debit_cursor.rowcount != 1:
            raise ValueError(f"Insufficient funds in account {sender_id}")

        credit_cursor = conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
            (amount_cents, recipient_id),
        )
        if credit_cursor.rowcount != 1:
            raise ValueError(f"Recipient account not found: {recipient_id}")

        new_sender_balance = sender_balance - amount_cents
        new_recipient_balance = recipient_balance + amount_cents

        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        if started_tx and conn.in_transaction:
            conn.commit()
    except Exception:
        _rollback_savepoint(conn, savepoint, started_tx)
        raise

    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
