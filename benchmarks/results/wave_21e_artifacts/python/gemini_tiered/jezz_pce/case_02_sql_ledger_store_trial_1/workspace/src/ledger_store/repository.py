"""Parameterized SQLite repository for atomic ledger operations."""

import sqlite3

import icontract

from jezz.guards import (
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
)
from ledger_store.contracts import AccountRecord, TransferReceipt


def _fetch_balance(conn: sqlite3.Connection, account_id: IdentifierStr) -> NonNegativeInt:
    """Fetch the current balance for an account or raise ValueError if missing."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown account: {account_id}")
    return int(row[0])


def _record_transfer(
    conn: sqlite3.Connection,
    tx_id: IdentifierStr,
    sender_id: IdentifierStr,
    recipient_id: IdentifierStr,
    amount_cents: PositiveInt,
) -> None:
    """Insert a unique transfer record or raise ValueError on duplicate tx_id."""
    try:
        conn.execute(
            "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?, ?)",
            (tx_id, sender_id, recipient_id, amount_cents),
        )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Duplicate or invalid transfer: {tx_id}") from err


def _apply_balance_delta(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
    delta_cents: int,
) -> None:
    """Apply a signed balance delta to an existing account."""
    cursor = conn.execute(
        "UPDATE accounts SET balance_cents = balance_cents + ? "
        "WHERE account_id = ? AND balance_cents + ? >= 0",
        (delta_cents, account_id, delta_cents),
    )
    if cursor.rowcount != 1:
        raise ValueError(f"Failed to update account balance for: {account_id}")


@icontract.ensure(lambda result: result is None)
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Initialize the accounts and transfers tables if they do not exist."""
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS accounts ("
            "account_id TEXT PRIMARY KEY, "
            "balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0))"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS transfers ("
            "tx_id TEXT PRIMARY KEY, "
            "sender_id TEXT NOT NULL, "
            "recipient_id TEXT NOT NULL, "
            "amount_cents INTEGER NOT NULL CHECK (amount_cents > 0), "
            "FOREIGN KEY (sender_id) REFERENCES accounts(account_id), "
            "FOREIGN KEY (recipient_id) REFERENCES accounts(account_id))"
        )


@icontract.require(lambda account_id, initial_cents: len(account_id) > 0 and initial_cents >= 0)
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


@icontract.require(lambda account_id: len(account_id) > 0)
@icontract.ensure(
    lambda result, account_id: result.account_id == account_id and result.balance_cents >= 0
)
@jezz_callable
def get_account(conn: sqlite3.Connection, account_id: IdentifierStr) -> AccountRecord:
    """Retrieve an existing ledger account by its identifier."""
    balance_cents = _fetch_balance(conn, account_id)
    return AccountRecord(account_id=account_id, balance_cents=balance_cents)


@icontract.require(
    lambda tx_id, sender_id, recipient_id, amount_cents: (
        len(tx_id) > 0
        and len(sender_id) > 0
        and len(recipient_id) > 0
        and sender_id != recipient_id
        and amount_cents > 0
    )
)
@icontract.ensure(
    lambda result, tx_id, amount_cents: (
        result.tx_id == tx_id
        and result.amount_cents == amount_cents
        and result.sender_balance_cents >= 0
        and result.recipient_balance_cents >= 0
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
    with conn:
        sender_balance = _fetch_balance(conn, sender_id)
        recipient_balance = _fetch_balance(conn, recipient_id)
        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient balance for {sender_id}: {sender_balance} < {amount_cents}"
            )
        _record_transfer(conn, tx_id, sender_id, recipient_id, amount_cents)
        _apply_balance_delta(conn, sender_id, -amount_cents)
        _apply_balance_delta(conn, recipient_id, amount_cents)
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=sender_balance - amount_cents,
        recipient_balance_cents=recipient_balance + amount_cents,
        amount_cents=amount_cents,
    )
