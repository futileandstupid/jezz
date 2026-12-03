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


def _fetch_balance(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
    role: IdentifierStr,
) -> NonNegativeInt:
    """Return the current balance in cents for an existing account."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown {role} account: {account_id}")
    return int(row[0])


@icontract.require(lambda conn: isinstance(conn, sqlite3.Connection))
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Create the accounts and transfers tables if they do not yet exist."""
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
            CREATE TABLE IF NOT EXISTS transfers (
                tx_id TEXT PRIMARY KEY,
                sender_id TEXT NOT NULL REFERENCES accounts(account_id),
                recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)
            )
            """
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
    """Insert a new ledger account with a non-negative initial balance."""
    try:
        with conn:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Account already exists or is invalid: {account_id}") from err
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(lambda account_id: len(account_id) > 0)
@icontract.ensure(
    lambda result, account_id: result.account_id == account_id and result.balance_cents >= 0
)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Fetch an existing ledger account by identifier."""
    balance_cents = _fetch_balance(conn, account_id, "ledger")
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
    try:
        with conn:
            sender_balance = _fetch_balance(conn, sender_id, "sender")
            if sender_balance < amount_cents:
                raise ValueError(
                    f"Insufficient funds in {sender_id}: {sender_balance} < {amount_cents}"
                )
            recipient_balance = _fetch_balance(conn, recipient_id, "recipient")
            new_sender_balance = sender_balance - amount_cents
            new_recipient_balance = recipient_balance + amount_cents
            conn.execute(
                """
                INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents)
                VALUES (?, ?, ?, ?)
                """,
                (tx_id, sender_id, recipient_id, amount_cents),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_sender_balance, sender_id),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_recipient_balance, recipient_id),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Transfer {tx_id} failed integrity check") from err
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_balance,
        recipient_balance_cents=new_recipient_balance,
        amount_cents=amount_cents,
    )


__all__ = (
    "create_account",
    "get_account",
    "init_ledger_schema",
    "transfer_cents",
)
