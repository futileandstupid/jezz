import sqlite3
from typing import Final

import icontract

from jezz.guards import (
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
)
from ledger_store.contracts import AccountRecord, TransferReceipt

_CREATE_ACCOUNTS_TABLE_SQL: Final[str] = (
    "CREATE TABLE IF NOT EXISTS accounts ("
    "account_id TEXT PRIMARY KEY, "
    "balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0))"
)
_CREATE_TRANSFERS_TABLE_SQL: Final[str] = (
    "CREATE TABLE IF NOT EXISTS transfers ("
    "tx_id TEXT PRIMARY KEY, "
    "sender_id TEXT NOT NULL, "
    "recipient_id TEXT NOT NULL, "
    "amount_cents INTEGER NOT NULL CHECK (amount_cents > 0), "
    "FOREIGN KEY (sender_id) REFERENCES accounts(account_id), "
    "FOREIGN KEY (recipient_id) REFERENCES accounts(account_id))"
)
_INSERT_ACCOUNT_SQL: Final[str] = (
    "INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)"
)
_SELECT_ACCOUNT_SQL: Final[str] = (
    "SELECT balance_cents FROM accounts WHERE account_id = ?"
)
_INSERT_TRANSFER_SQL: Final[str] = (
    "INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) "
    "VALUES (?, ?, ?, ?)"
)
_DEBIT_ACCOUNT_SQL: Final[str] = (
    "UPDATE accounts SET balance_cents = balance_cents - ? "
    "WHERE account_id = ? AND balance_cents >= ?"
)
_CREDIT_ACCOUNT_SQL: Final[str] = (
    "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?"
)


@icontract.require(lambda conn: conn is not None)
@icontract.ensure(lambda result: result is None)
@jezz_callable
def init_ledger_schema(conn: sqlite3.Connection) -> None:
    """Initialize the accounts and transfers tables if they do not exist."""
    with conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(_CREATE_ACCOUNTS_TABLE_SQL)
        conn.execute(_CREATE_TRANSFERS_TABLE_SQL)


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
        with conn:
            conn.execute(_INSERT_ACCOUNT_SQL, (account_id, initial_cents))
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
    """Fetch an existing ledger account by identifier."""
    row = conn.execute(_SELECT_ACCOUNT_SQL, (account_id,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown account: {account_id!r}")
    return AccountRecord(account_id=account_id, balance_cents=int(row[0]))


def _fetch_balance(conn: sqlite3.Connection, account_id: IdentifierStr, role: str) -> int:
    row = conn.execute(_SELECT_ACCOUNT_SQL, (account_id,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown {role} account: {account_id!r}")
    return int(row[0])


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
    """Execute an atomic, parameterized cent transfer between two distinct accounts."""
    if sender_id == recipient_id:
        raise ValueError(f"Self-transfer is not permitted for account {sender_id!r}")
    with conn:
        sender_balance = _fetch_balance(conn, sender_id, "sender")
        recipient_balance = _fetch_balance(conn, recipient_id, "recipient")
        if sender_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds in {sender_id!r}: "
                f"balance {sender_balance} < amount {amount_cents}"
            )
        try:
            conn.execute(
                _INSERT_TRANSFER_SQL,
                (tx_id, sender_id, recipient_id, amount_cents),
            )
        except sqlite3.IntegrityError as err:
            raise ValueError(f"Duplicate transaction id: {tx_id!r}") from err
        debit_cur = conn.execute(
            _DEBIT_ACCOUNT_SQL, (amount_cents, sender_id, amount_cents)
        )
        if debit_cur.rowcount != 1:
            raise ValueError(f"Failed to debit sender account {sender_id!r}")
        credit_cur = conn.execute(_CREDIT_ACCOUNT_SQL, (amount_cents, recipient_id))
        if credit_cur.rowcount != 1:
            raise ValueError(f"Failed to credit recipient account {recipient_id!r}")
    return TransferReceipt(
        tx_id=tx_id,
        sender_balance_cents=sender_balance - amount_cents,
        recipient_balance_cents=recipient_balance + amount_cents,
        amount_cents=amount_cents,
    )
