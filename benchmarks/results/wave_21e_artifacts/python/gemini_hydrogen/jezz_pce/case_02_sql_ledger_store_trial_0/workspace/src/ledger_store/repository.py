"""Parameterized SQLite ledger repository with atomic transfer conservation."""

import sqlite3

import icontract

from jezz.guards import (
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
    ShortText,
    jezz_callable,
)
from ledger_store.contracts import AccountRecord, TransferReceipt


def _fetch_balance(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
    role: ShortText,
) -> NonNegativeInt:
    """Fetch an account balance or raise ValueError if the account does not exist."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown {role} account: {account_id}")
    return int(row[0])


@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Create the accounts and transfers tables if they do not already exist."""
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


@icontract.require(lambda account_id: len(account_id) > 0, "account_id must be non-empty")
@icontract.require(lambda initial_cents: initial_cents >= 0, "initial_cents must be non-negative")
@icontract.ensure(
    lambda account_id, initial_cents, result: (
        result.account_id == account_id and result.balance_cents == initial_cents
    ),
    "Created account record must match inputs.",
)
@jezz_callable
def create_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
    initial_cents: NonNegativeInt,
) -> AccountRecord:
    """Insert a new account with an initial non-negative balance."""
    try:
        with conn:
            conn.execute(
                "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
                (account_id, initial_cents),
            )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Account already exists: {account_id}") from err
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(lambda account_id: len(account_id) > 0, "account_id must be non-empty")
@icontract.ensure(
    lambda account_id, result: result.account_id == account_id and result.balance_cents >= 0,
    "Returned account record must match account_id and have non-negative balance.",
)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Fetch an existing account record by ID, raising ValueError if missing."""
    balance = _fetch_balance(conn, account_id, "target")
    return AccountRecord(account_id=account_id, balance_cents=balance)


@icontract.require(lambda tx_id: len(tx_id) > 0, "tx_id must be non-empty")
@icontract.require(lambda sender_id: len(sender_id) > 0, "sender_id must be non-empty")
@icontract.require(lambda recipient_id: len(recipient_id) > 0, "recipient_id must be non-empty")
@icontract.require(lambda sender_id, recipient_id: sender_id != recipient_id, "Self-transfers are not allowed")
@icontract.require(lambda amount_cents: amount_cents > 0, "amount_cents must be positive")
@icontract.ensure(
    lambda tx_id, amount_cents, result: (
        result.tx_id == tx_id
        and result.amount_cents == amount_cents
        and result.sender_balance_cents >= 0
        and result.recipient_balance_cents >= amount_cents
    ),
    "TransferReceipt must reflect exact tx_id, amount, and valid post-transfer balances.",
)
@jezz_callable
def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: IdentifierStr,
    sender_id: IdentifierStr,
    recipient_id: IdentifierStr,
    amount_cents: PositiveInt,
) -> TransferReceipt:
    """Execute an atomic, parameterized transfer between two distinct accounts."""
    with conn:
        sender_bal = _fetch_balance(conn, sender_id, "sender")
        recipient_bal = _fetch_balance(conn, recipient_id, "recipient")
        if sender_bal < amount_cents:
            raise ValueError(f"Insufficient funds in sender account: {sender_id}")
        new_sender_bal = sender_bal - amount_cents
        new_recipient_bal = recipient_bal + amount_cents
        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_sender_bal, sender_id),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE account_id = ?",
            (new_recipient_bal, recipient_id),
        )
        try:
            conn.execute(
                "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as err:
            raise ValueError(f"Duplicate transaction id: {tx_id}") from err
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=new_sender_bal,
        recipient_balance_cents=new_recipient_bal,
        amount_cents=amount_cents,
    )
