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


@icontract.require(lambda conn: conn is not None)
@icontract.ensure(lambda result: result is None)
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Create ledger accounts and transfers tables if they do not exist."""
    with conn:
        conn.execute("PRAGMA foreign_keys = ON")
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
                sender_id TEXT NOT NULL REFERENCES accounts(account_id),
                recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)
            )
            """
        )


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
    """Insert a new ledger account and return its initial snapshot."""
    if not account_id:
        raise ValueError("account_id must not be empty")
    if initial_cents < 0:
        raise ValueError("initial_cents must be non-negative")
    try:
        with conn:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Account already exists: {account_id!r}") from err
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(lambda account_id: len(account_id) >= 1)
@icontract.ensure(
    lambda result, account_id: (
        result.account_id == account_id and result.balance_cents >= 0
    )
)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Fetch an existing ledger account by ID or raise ValueError."""
    if not account_id:
        raise ValueError("account_id must not be empty")
    row = conn.execute(
        "SELECT account_id, balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown account: {account_id!r}")
    return AccountRecord(account_id=str(row[0]), balance_cents=int(row[1]))


@icontract.require(
    lambda tx_id, sender_id, recipient_id, amount_cents: (
        len(tx_id) >= 1
        and len(sender_id) >= 1
        and len(recipient_id) >= 1
        and sender_id != recipient_id
        and amount_cents > 0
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
    """Atomically transfer integer cents between two distinct accounts."""
    if amount_cents <= 0:
        raise ValueError("amount_cents must be positive")
    if sender_id == recipient_id:
        raise ValueError("Self-transfers are not permitted")
    with conn:
        sender = get_account(conn, sender_id)
        recipient = get_account(conn, recipient_id)
        if sender.balance_cents < amount_cents:
            raise ValueError(
                f"Insufficient funds in {sender_id!r}: "
                f"balance={sender.balance_cents}, amount={amount_cents}"
            )
        try:
            conn.execute(
                """
                INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents)
                VALUES (?, ?, ?, ?)
                """,
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as err:
            raise ValueError(f"Duplicate or invalid transfer: {tx_id!r}") from err
        conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ?",
            (amount_cents, sender_id),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
            (amount_cents, recipient_id),
        )
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=sender.balance_cents - amount_cents,
        recipient_balance_cents=recipient.balance_cents + amount_cents,
        amount_cents=amount_cents,
    )
