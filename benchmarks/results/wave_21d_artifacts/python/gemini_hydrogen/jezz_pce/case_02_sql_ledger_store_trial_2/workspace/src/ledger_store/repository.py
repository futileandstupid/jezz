"""Parameterized SQLite ledger repository with atomic transfer conservation."""

import sqlite3

import icontract

from jezz.guards import IdentifierStr, NonNegativeInt, PositiveInt, jezz_callable
from ledger_store.contracts import AccountRecord, TransferReceipt

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);
CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY,
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)
);
"""


def _fetch_balance_cents(conn: sqlite3.Connection, account_id: str) -> int:
    """Fetch an account balance in cents or raise ValueError if missing."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown account: {account_id}")
    return int(row[0])


@icontract.ensure(lambda result: result is None)
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Initialize the accounts and transfers tables in the SQLite database."""
    with conn:
        conn.executescript(_SCHEMA_SQL)


@icontract.require(
    lambda account_id, initial_cents: len(account_id) >= 1 and initial_cents >= 0
)
@icontract.ensure(
    lambda result, account_id, initial_cents: (
        result.account_id == account_id and result.balance_cents == initial_cents
    )
)
@jezz_callable
def create_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
    initial_cents: NonNegativeInt,
) -> AccountRecord:
    """Create a new ledger account with an initial non-negative balance."""
    try:
        with conn:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Account already exists: {account_id}") from err
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(lambda account_id: len(account_id) >= 1)
@icontract.ensure(lambda result, account_id: result.account_id == account_id)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Retrieve an existing account record or raise ValueError if unknown."""
    balance_cents = _fetch_balance_cents(conn, account_id)
    return AccountRecord(account_id=account_id, balance_cents=balance_cents)


@icontract.require(
    lambda tx_id, sender_id, recipient_id, amount_cents: (
        len(tx_id) >= 1
        and len(sender_id) >= 1
        and len(recipient_id) >= 1
        and sender_id != recipient_id
        and amount_cents >= 1
    )
)
@icontract.ensure(
    lambda result, tx_id, amount_cents: (
        result.tx_id == tx_id and result.amount_cents == amount_cents
    )
)
@jezz_callable
def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: IdentifierStr,
    sender_id: IdentifierStr,
    recipient_id: IdentifierStr,
    amount_cents: PositiveInt,
) -> TransferReceipt:
    """Execute an atomic parameterized transfer between two distinct accounts."""
    if sender_id == recipient_id:
        raise ValueError(f"Self-transfer is not allowed for account: {sender_id}")
    with conn:
        sender_balance = _fetch_balance_cents(conn, sender_id)
        recipient_balance = _fetch_balance_cents(conn, recipient_id)
        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds in account {sender_id}: "
                f"{sender_balance} < {amount_cents}"
            )
        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
                "VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as err:
            raise ValueError(f"Duplicate transfer tx_id: {tx_id}") from err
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
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )
