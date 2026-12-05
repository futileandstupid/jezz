# Specification: SQLite Ledger Store (`ledger_store`)

## 1. Overview

The `ledger_store` package provides a type-safe, atomic SQLite-backed financial ledger storing account balances and transfer records in exact integer cents. All database operations use parameterized SQL queries (`?`), enforce strict input validation with descriptive `ValueError` exceptions, and guarantee zero partial mutations on failed transfers.

## 2. Target Package Layout & Public Signatures

- `src/ledger_store/contracts.py`
- `src/ledger_store/repository.py`
- `tests/test_ledger_store.py`

### 2.1 `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel


class AccountRecord(BaseModel):
    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

### 2.2 `src/ledger_store/repository.py`

```python
import sqlite3
from ledger_store.contracts import AccountRecord, TransferReceipt


def init_ledger_schema(conn: sqlite3.Connection) -> None: ...
def create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord: ...
def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord: ...
def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt: ...
```

## 3. Persona User Stories

1. **Schema Initialization**
   As a backend service operator, I want to initialize the ledger database schema idempotently, so that accounts and transfer tables are ready before any ledger operations run.

2. **Account Creation**
   As a ledger integrator, I want to create accounts with a non-negative integer cent balance and unique identifier, so that invalid or duplicate accounts cannot corrupt the ledger.

3. **Account Lookup**
   As a ledger consumer, I want to retrieve an account's current state by its identifier, so that I can inspect its exact balance or receive a clear error if it does not exist.

4. **Atomic Cent Transfers**
   As a payment processor, I want to transfer a positive integer number of cents between two distinct accounts under a unique transaction ID, so that balances update atomically with strict conservation of cents and no overdrafts or duplicate processing.

## 4. EARS Requirements

- **REQ-01 (Schema Initialization):** WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the required `accounts` and `transfers` tables (and any uniqueness constraints) idempotently using `CREATE TABLE IF NOT EXISTS`.
- **REQ-02 (Account Creation):** WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL persist the account using parameterized SQL and return an `AccountRecord` with matching `account_id` and `balance_cents`.
- **REQ-03 (Invalid Account Creation Rejection):** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, `initial_cents < 0`, or an `account_id` that already exists, THE SYSTEM SHALL raise `ValueError` without modifying existing ledger state.
- **REQ-04 (Account Retrieval):** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return an `AccountRecord` reflecting the current persisted `balance_cents`.
- **REQ-05 (Unknown Account Retrieval):** WHEN `get_account(conn, account_id)` is called for an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-06 (Atomic Transfer Execution):** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid, distinct existing accounts, a unique non-empty `tx_id`, `amount_cents > 0`, and `sender_balance >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id`, and return a `TransferReceipt` containing the updated balances and `amount_cents`.
- **REQ-07 (Transfer Validation & Overdraft Protection):** WHEN `transfer_cents` is called with `amount_cents <= 0`, an empty `tx_id`, `sender_id == recipient_id`, an unknown `sender_id` or `recipient_id`, a duplicate `tx_id`, or `amount_cents > sender_balance`, THE SYSTEM SHALL raise `ValueError` and roll back or avoid any partial mutations to account balances or transfer records.
- **REQ-08 (Exact Integer Arithmetic & SQL Safety):** WHEN executing any balance calculation or SQL statement, THE SYSTEM SHALL use exact `int` arithmetic (never `float`) and parameterized `?` placeholders.

## 5. Acceptance Scenarios

#### Scenario: Initialize ledger schema idempotently
GIVEN a fresh SQLite connection `conn`
WHEN `init_ledger_schema(conn)` is called once and then called a second time
THEN both calls succeed without error and the ledger tables exist.

#### Scenario: Create and retrieve a valid account
GIVEN an initialized ledger database
WHEN `create_account(conn, "acct-1", 1500)` is called followed by `get_account(conn, "acct-1")`
THEN both return `AccountRecord(account_id="acct-1", balance_cents=1500)`.

#### Scenario: Reject invalid or duplicate account creation
GIVEN an initialized ledger database with existing account `"acct-1"`
WHEN `create_account` is called with `account_id=""`, `initial_cents=-1`, or duplicate `account_id="acct-1"`
THEN `ValueError` is raised in each case and existing account balances remain unchanged.

#### Scenario: Raise ValueError on unknown account lookup
GIVEN an initialized ledger database
WHEN `get_account(conn, "missing-acct")` is called
THEN `ValueError` is raised.

#### Scenario: Execute valid atomic transfer
GIVEN accounts `"alice"` with `1000` cents and `"bob"` with `250` cents
WHEN `transfer_cents(conn, "tx-001", "alice", "bob", 400)` is called
THEN it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)` and persisted balances are `600` and `650`.

#### Scenario: Reject non-positive amount, self-transfer, unknown account, duplicate tx_id, or overdraft without partial mutations
GIVEN accounts `"alice"` with `500` cents, `"bob"` with `200` cents, and completed transfer `"tx-001"`
WHEN `transfer_cents` is called with `amount_cents <= 0`, `sender_id == recipient_id`, an unknown sender or recipient, duplicate `"tx-001"`, or `amount_cents=600` (overdraft)
THEN `ValueError` is raised and `"alice"` remains at `500` cents and `"bob"` remains at `200` cents.
