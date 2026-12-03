# Specification: SQLite Ledger Store (`ledger_store`)

## 1. Overview

The `ledger_store` package provides a type-safe, SQLite-backed financial ledger storing account balances and transfer records in exact integer cents. All database operations use parameterized SQLite queries (`?`) and execute transfers atomically so that failed or invalid transfers leave no partial mutations.

### Package & File Layout
- `src/ledger_store/contracts.py` — Pydantic v2 data models for accounts and transfer receipts.
- `src/ledger_store/repository.py` — SQLite schema initialization and repository operations.
- `tests/test_ledger_store.py` — `pytest` unit test suite covering normal flows and edge cases.

---

## 2. Public Contracts & Signatures

### `src/ledger_store/contracts.py`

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

### `src/ledger_store/repository.py`

```python
import sqlite3
from ledger_store.contracts import AccountRecord, TransferReceipt

def init_ledger_schema(conn: sqlite3.Connection) -> None: ...

def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord: ...

def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord: ...

def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt: ...
```

---

## 3. Persona User Stories

- **Story 1 — Schema Initialization:** As a backend service operator, I want to initialize the SQLite ledger schema idempotently on a database connection, so that accounts and transfer tables are ready before any ledger operations run.
- **Story 2 — Account Creation:** As a ledger client, I want to create an account with a unique non-empty identifier and a non-negative integer cent balance, so that accounts start with valid, exact balances.
- **Story 3 — Account Lookup:** As a ledger client, I want to retrieve an account's current state by `account_id`, so that I can inspect its exact balance in cents or receive a clear error if it does not exist.
- **Story 4 — Atomic Cent Transfer:** As a payment processor, I want to transfer a positive integer amount of cents between two distinct accounts with a unique `tx_id`, so that balances are conserved atomically and invalid, duplicate, or overdraft transfers fail without partial mutations.

---

## 4. EARS Requirements

### Schema & Data Modeling
- **REQ-01:** WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the `accounts` and `transfers` tables (and any required constraints/indexes) using `CREATE TABLE IF NOT EXISTS` so that repeated invocations are idempotent.
- **REQ-02:** THE SYSTEM SHALL represent all monetary values as exact integers (`int`) in cents and SHALL NOT use floating-point arithmetic (`float`) anywhere in balance or transfer calculations.
- **REQ-03:** THE SYSTEM SHALL use parameterized SQL placeholders (`?`) for all database reads and writes.

### Account Creation & Retrieval
- **REQ-04:** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-05:** WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-06:** WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists, THE SYSTEM SHALL raise `ValueError` without modifying the existing account.
- **REQ-07:** WHEN `create_account(conn, account_id, initial_cents)` succeeds, THE SYSTEM SHALL persist the account and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-08:** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return an `AccountRecord` with the persisted `account_id` and `balance_cents`.
- **REQ-09:** WHEN `get_account(conn, account_id)` is called for an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.

### Atomic Transfers
- **REQ-10:** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with an empty or whitespace-only `tx_id`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer rows.
- **REQ-11:** WHEN `transfer_cents` is called with `amount_cents <= 0`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer rows.
- **REQ-12:** WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer rows.
- **REQ-13:** WHEN `transfer_cents` is called and either `sender_id` or `recipient_id` does not exist, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer rows.
- **REQ-14:** WHEN `transfer_cents` is called with a `tx_id` that has already been recorded, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer rows.
- **REQ-15:** WHEN `transfer_cents` is called and the sender's `balance_cents < amount_cents`, THE SYSTEM SHALL raise `ValueError` (rejecting the overdraft) without mutating any account or transfer rows.
- **REQ-16:** WHEN `transfer_cents` succeeds, THE SYSTEM SHALL atomically debit `amount_cents` from `sender_id`, credit `amount_cents` to `recipient_id`, record the `tx_id` in `transfers`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-17:** IF an unexpected database error occurs during `transfer_cents`, THE SYSTEM SHALL roll back the transaction so no partial mutations persist and propagate a descriptive error.

---

## 5. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- GIVEN an open `sqlite3.Connection`
- WHEN `init_ledger_schema(conn)` is called twice in succession
- THEN both calls succeed without error and the ledger tables exist.

#### Scenario: Create and retrieve an account
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "alice", 5000)` is called followed by `get_account(conn, "alice")`
- THEN `create_account` returns `AccountRecord(account_id="alice", balance_cents=5000)` and `get_account` returns the identical `AccountRecord`.

#### Scenario: Reject invalid account creation
- GIVEN an initialized ledger database with existing account `"alice"`
- WHEN `create_account` is called with `""`, negative `initial_cents` (e.g. `-1`), or duplicate `"alice"`
- THEN each call raises `ValueError` and `"alice"`'s balance remains unchanged.

#### Scenario: Raise ValueError for unknown account lookup
- GIVEN an initialized ledger database with no account `"unknown"`
- WHEN `get_account(conn, "unknown")` is called
- THEN `ValueError` is raised.

#### Scenario: Execute atomic transfer and conserve total cents
- GIVEN accounts `"alice"` with `1000` cents and `"bob"` with `250` cents
- WHEN `transfer_cents(conn, "tx-1", "alice", "bob", 400)` is called
- THEN it returns `TransferReceipt(tx_id="tx-1", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- AND `get_account(conn, "alice").balance_cents == 600` and `get_account(conn, "bob").balance_cents == 650`.

#### Scenario: Reject non-positive amount, self-transfer, or unknown accounts without partial mutation
- GIVEN accounts `"alice"` with `1000` cents and `"bob"` with `250` cents
- WHEN `transfer_cents` is called with `amount_cents=0`, `amount_cents=-50`, `sender_id == recipient_id`, or an unknown `sender_id`/`recipient_id`
- THEN `ValueError` is raised in each case and both `"alice"` and `"bob"` retain `1000` and `250` cents respectively.

#### Scenario: Reject overdraft without partial mutation
- GIVEN accounts `"alice"` with `300` cents and `"bob"` with `250` cents
- WHEN `transfer_cents(conn, "tx-overdraft", "alice", "bob", 301)` is called
- THEN `ValueError` is raised and balances remain `300` and `250` cents with no transfer recorded for `"tx-overdraft"`.

#### Scenario: Reject duplicate tx_id without double-applying transfer
- GIVEN a completed transfer `"tx-1"` of `400` cents from `"alice"` to `"bob"`
- WHEN `transfer_cents(conn, "tx-1", "alice", "bob", 400)` is called a second time
- THEN `ValueError` is raised and balances remain unchanged from after the first transfer.
