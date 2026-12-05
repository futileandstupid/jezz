"""Parameterized SQLite ledger repository with atomic transfer conservation."""

import sqlite3

import icontract
from jezz.guards import (
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
)

from ledger_store.contracts import AccountRecord, TransferReceipt

_CREATE_ACCOUNTS_SQL = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY NOT NULL CHECK (length(account_id) > 0),
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
)
"""

_CREATE_TRANSFERS_SQL = """
CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY NOT NULL CHECK (length(tx_id) > 0),
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    CHECK (sender_id != recipient_id)
)
"""


def _fetch_balance(conn: sqlite3.Connection, account_id: str, role: str) -> int:
    """Fetch the current cent balance for an existing account or raise ValueError."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown {role} account: {account_id}")
    return int(row[0])


@icontract.require(lambda conn: conn is not None)
@icontract.ensure(lambda result: result is None)
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Initialize the accounts and transfers tables in the SQLite database."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(_CREATE_ACCOUNTS_SQL)
    conn.execute(_CREATE_TRANSFERS_SQL)
    conn.commit()


@icontract.require(
    lambda account_id, initial_cents: len(account_id) >= 1 and initial_cents >= 0,
)
@icontract.ensure(
    lambda result, account_id, initial_cents: (
        result.account_id == account_id and result.balance_cents == initial_cents
    ),
)
@jezz_callable
def create_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
    initial_cents: NonNegativeInt,
) -> AccountRecord:
    """Create a new ledger account with a non-negative initial balance."""
    try:
        conn.execute(
            "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
            (account_id, initial_cents),
        )
        conn.commit()
    except sqlite3.IntegrityError as err:
        conn.rollback()
        raise ValueError(f"Account already exists: {account_id}") from err
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(lambda account_id: len(account_id) >= 1)
@icontract.ensure(
    lambda result, account_id: (
        result.account_id == account_id and result.balance_cents >= 0
    ),
)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Retrieve an existing ledger account by its identifier."""
    balance_cents = _fetch_balance(conn, account_id, "ledger")
    return AccountRecord(account_id=account_id, balance_cents=balance_cents)


@icontract.require(
    lambda tx_id, sender_id, recipient_id, amount_cents: (
        len(tx_id) >= 1
        and len(sender_id) >= 1
        and len(recipient_id) >= 1
        and sender_id != recipient_id
        and amount_cents > 0
    ),
)
@icontract.ensure(
    lambda result, tx_id, amount_cents: (
        result.tx_id == tx_id
        and result.amount_cents == amount_cents
        and result.sender_balance_cents >= 0
        and result.recipient_balance_cents >= amount_cents
    ),
)
@jezz_callable
def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: IdentifierStr,
    sender_id: IdentifierStr,
    recipient_id: IdentifierStr,
    amount_cents: PositiveInt,
) -> TransferReceipt:
    """Atomically transfer cents from sender to recipient without partial mutations."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        sender_balance = _fetch_balance(conn, sender_id, "sender")
        recipient_balance = _fetch_balance(conn, recipient_id, "recipient")
        if sender_balance < amount_cents:
            raise ValueError(f"Insufficient funds in sender account: {sender_id}")
        conn.execute(
            "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?, ?)",
            (tx_id, sender_id, recipient_id, amount_cents),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ?",
            (amount_cents, sender_id),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
            (amount_cents, recipient_id),
        )
        conn.commit()
    except (sqlite3.Error, ValueError) as err:
        conn.rollback()
        raise ValueError(f"Atomic transfer failed for tx_id={tx_id}: {err}") from err
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=sender_balance - amount_cents,
        recipient_balance_cents=recipient_balance + amount_cents,
        amount_cents=amount_cents,
    )
