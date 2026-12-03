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


def _fetch_balance(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
    role: str,
) -> int:
    """Fetch the current cent balance for an account or raise ValueError."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown {role} account: {account_id!r}")
    return int(row[0])


@icontract.require(lambda conn: isinstance(conn, sqlite3.Connection))
@icontract.ensure(lambda result: result is None)
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Initialize accounts and transfers tables with integrity constraints."""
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
                sender_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                FOREIGN KEY (sender_id) REFERENCES accounts (account_id),
                FOREIGN KEY (recipient_id) REFERENCES accounts (account_id)
            )
            """
        )


@icontract.require(
    lambda account_id, initial_cents: len(account_id) > 0 and initial_cents >= 0,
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
    """Create a new ledger account with an initial non-negative cent balance."""
    try:
        with conn:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Account already exists: {account_id!r}") from err
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(lambda account_id: len(account_id) > 0)
@icontract.ensure(
    lambda result, account_id: result.account_id == account_id and result.balance_cents >= 0,
)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Retrieve an existing account snapshot or raise ValueError if unknown."""
    balance_cents = _fetch_balance(conn, account_id, "target")
    return AccountRecord(account_id=account_id, balance_cents=balance_cents)


@icontract.require(
    lambda tx_id, sender_id, recipient_id, amount_cents: (
        len(tx_id) > 0
        and len(sender_id) > 0
        and len(recipient_id) > 0
        and sender_id != recipient_id
        and amount_cents > 0
    ),
)
@icontract.ensure(
    lambda result, tx_id, amount_cents: (
        result.tx_id == tx_id and result.amount_cents == amount_cents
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
    """Execute an atomic parameterized transfer between two distinct accounts."""
    try:
        with conn:
            sender_balance = _fetch_balance(conn, sender_id, "sender")
            if sender_balance < amount_cents:
                raise ValueError(
                    f"Insufficient balance for {sender_id!r}: "
                    f"{sender_balance} < {amount_cents}"
                )
            recipient_balance = _fetch_balance(conn, recipient_id, "recipient")
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
                "VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = balance_cents - ? "
                "WHERE account_id = ? AND balance_cents >= ?",
                (amount_cents, sender_id, amount_cents),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = balance_cents + ? "
                "WHERE account_id = ?",
                (amount_cents, recipient_id),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Duplicate or invalid transfer {tx_id!r}") from err
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=sender_balance - amount_cents,
        recipient_balance_cents=recipient_balance + amount_cents,
        amount_cents=amount_cents,
    )
