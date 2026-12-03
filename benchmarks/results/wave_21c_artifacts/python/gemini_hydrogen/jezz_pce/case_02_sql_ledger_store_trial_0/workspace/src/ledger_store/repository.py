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


def _fetch_balance(conn: sqlite3.Connection, account_id: str) -> int:
    """Fetch the current balance in cents for an account or raise ValueError."""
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
    """Initialize the accounts and transfers tables if they do not exist."""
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
                sender_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                FOREIGN KEY (sender_id) REFERENCES accounts (account_id),
                FOREIGN KEY (recipient_id) REFERENCES accounts (account_id)
            )
            """
        )


@icontract.require(lambda account_id: len(account_id) > 0)
@icontract.require(lambda initial_cents: initial_cents >= 0)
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
@icontract.ensure(lambda result, account_id: result.account_id == account_id)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Retrieve an existing ledger account snapshot by account_id."""
    balance_cents = _fetch_balance(conn, account_id)
    return AccountRecord(account_id=account_id, balance_cents=balance_cents)


@icontract.require(lambda tx_id: len(tx_id) > 0)
@icontract.require(lambda sender_id, recipient_id: sender_id != recipient_id)
@icontract.require(lambda amount_cents: amount_cents > 0)
@icontract.ensure(
    lambda result, tx_id, amount_cents: (
        result.tx_id == tx_id
        and result.amount_cents == amount_cents
        and result.recipient_balance_cents >= amount_cents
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
    """Atomically transfer amount_cents from sender_id to recipient_id."""
    try:
        with conn:
            sender_before = _fetch_balance(conn, sender_id)
            _fetch_balance(conn, recipient_id)
            if sender_before < amount_cents:
                raise ValueError(
                    f"Insufficient funds in {sender_id}: "
                    f"{sender_before} < {amount_cents}"
                )
            conn.execute(
                """
                INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents)
                VALUES (?, ?, ?, ?)
                """,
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
            sender_after = _fetch_balance(conn, sender_id)
            recipient_after = _fetch_balance(conn, recipient_id)
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Duplicate or invalid transfer: {tx_id}") from err
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=sender_after,
        recipient_balance_cents=recipient_after,
        amount_cents=amount_cents,
    )
