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


def _fetch_balance(conn: sqlite3.Connection, account_id: IdentifierStr) -> int:
    """Fetch the integer balance for an existing account or raise ValueError."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown account: '{account_id}'.")
    return int(row[0])


@icontract.require(lambda conn: isinstance(conn, sqlite3.Connection))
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
                FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
                FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
            )
            """
        )


@icontract.require(
    lambda conn, account_id, initial_cents: (
        isinstance(conn, sqlite3.Connection)
        and len(account_id.strip()) > 0
        and initial_cents >= 0
    )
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
    """Create a new ledger account with a non-negative initial balance."""
    if len(account_id.strip()) == 0:
        raise ValueError("Account id must not be empty or whitespace.")
    if initial_cents < 0:
        raise ValueError(f"Initial balance must be non-negative, got {initial_cents}.")
    try:
        with conn:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Account '{account_id}' already exists.") from err
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(
    lambda conn, account_id: (
        isinstance(conn, sqlite3.Connection) and len(account_id.strip()) > 0
    )
)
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
    """Retrieve an existing account snapshot by account_id."""
    balance = _fetch_balance(conn, account_id)
    return AccountRecord(account_id=account_id, balance_cents=balance)


@icontract.require(
    lambda conn, tx_id, sender_id, recipient_id, amount_cents: (
        isinstance(conn, sqlite3.Connection)
        and len(tx_id.strip()) > 0
        and len(sender_id.strip()) > 0
        and len(recipient_id.strip()) > 0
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
    """Execute an atomic parameterized transfer between two distinct accounts."""
    if sender_id == recipient_id:
        raise ValueError(f"Self-transfer is not allowed for '{sender_id}'.")
    if amount_cents <= 0:
        raise ValueError(f"Transfer amount must be positive, got {amount_cents}.")
    try:
        with conn:
            sender_bal = _fetch_balance(conn, sender_id)
            recipient_bal = _fetch_balance(conn, recipient_id)
            if sender_bal < amount_cents:
                raise ValueError(
                    f"Insufficient funds in '{sender_id}': {sender_bal} < {amount_cents}."
                )
            new_sender_bal = sender_bal - amount_cents
            new_recipient_bal = recipient_bal + amount_cents
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
                "VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_sender_bal, sender_id),
            )
            conn.execute(
                "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
                (new_recipient_bal, recipient_id),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Duplicate transaction id: '{tx_id}'.") from err
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_bal,
        recipient_balance_cents=new_recipient_bal,
        amount_cents=amount_cents,
    )
