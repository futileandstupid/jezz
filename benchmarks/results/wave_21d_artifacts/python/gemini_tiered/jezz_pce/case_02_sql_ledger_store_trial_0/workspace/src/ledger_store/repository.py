"""Parameterized SQLite repository for atomic ledger operations."""

import sqlite3

import icontract

from jezz.guards import IdentifierStr, NonNegativeInt, PositiveInt, jezz_callable
from ledger_store.contracts import AccountRecord, TransferReceipt


def _fetch_balance(conn: sqlite3.Connection, account_id: IdentifierStr, role: str) -> int:
    """Fetch an account balance or raise ValueError if the account does not exist."""
    row = conn.execute(
        "SELECT balance_cents FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown {role} account: {account_id!r}")
    return int(row[0])


def _execute_transfer(
    conn: sqlite3.Connection,
    tx_id: IdentifierStr,
    sender_id: IdentifierStr,
    recipient_id: IdentifierStr,
    amount_cents: PositiveInt,
) -> TransferReceipt:
    """Validate balances, record transfer, and update both accounts inside an active savepoint."""
    sender_balance = _fetch_balance(conn, sender_id, "sender")
    recipient_balance = _fetch_balance(conn, recipient_id, "recipient")
    if sender_balance < amount_cents:
        raise ValueError(
            f"Insufficient funds in {sender_id!r}: {sender_balance} < {amount_cents}"
        )
    new_sender_balance = sender_balance - amount_cents
    new_recipient_balance = recipient_balance + amount_cents
    try:
        conn.execute(
            "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?, ?)",
            (tx_id, sender_id, recipient_id, amount_cents),
        )
    except sqlite3.IntegrityError as err:
        raise ValueError(f"Duplicate or invalid transaction id: {tx_id!r}") from err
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


@icontract.require(lambda conn: conn is not None)
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Initialize accounts and transfers tables if they do not already exist."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS accounts ("
        "account_id TEXT PRIMARY KEY, "
        "balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS transfers ("
        "tx_id TEXT PRIMARY KEY, "
        "sender_id TEXT NOT NULL REFERENCES accounts(account_id), "
        "recipient_id TEXT NOT NULL REFERENCES accounts(account_id), "
        "amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)"
        ")"
    )
    conn.commit()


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
    """Create a new ledger account with a non-negative initial balance."""
    try:
        conn.execute(
            "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)",
            (account_id, initial_cents),
        )
    except sqlite3.IntegrityError as err:
        conn.rollback()
        raise ValueError(f"Account already exists: {account_id!r}") from err
    conn.commit()
    return AccountRecord(account_id=account_id, balance_cents=initial_cents)


@icontract.require(lambda account_id: len(account_id) >= 1)
@icontract.ensure(lambda result, account_id: result.account_id == account_id)
@jezz_callable
def get_account(
    conn: sqlite3.Connection,
    account_id: IdentifierStr,
) -> AccountRecord:
    """Fetch an existing ledger account or raise ValueError if unknown."""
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
    """Atomically transfer cents between distinct accounts and record the transaction."""
    if sender_id == recipient_id:
        raise ValueError("Self-transfers are not permitted")
    if amount_cents <= 0:
        raise ValueError("Transfer amount must be positive")
    conn.execute("SAVEPOINT ledger_transfer")
    try:
        receipt = _execute_transfer(conn, tx_id, sender_id, recipient_id, amount_cents)
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT ledger_transfer")
        conn.execute("RELEASE SAVEPOINT ledger_transfer")
        raise
    conn.execute("RELEASE SAVEPOINT ledger_transfer")
    conn.commit()
    return receipt
