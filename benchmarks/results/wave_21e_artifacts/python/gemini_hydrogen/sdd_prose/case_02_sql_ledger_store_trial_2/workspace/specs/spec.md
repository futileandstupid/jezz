# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview

`ledger_store` is a Python 3.14 SQLite-backed ledger package providing strongly typed Pydantic v2 data contracts and atomic, integer-exact account and transfer operations.

### Target Package Layout
- `src/ledger_store/contracts.py`
- `src/ledger_store/repository.py`
- `tests/test_ledger_store.py`

---

## 2. Exact Public Signatures & Data Contracts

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

---

## 3. Persona User Stories

- **US-1 (Ledger Administrator — Schema Initialization):** As a ledger administrator, I want to initialize the SQLite ledger schema idempotently, so that accounts and transfer records are persisted reliably with relational integrity.
- **US-2 (Account Operator — Account Creation):** As an account operator, I want to create ledger accounts with an exact non-negative integer cent balance, so that accounts start in a valid, auditable state without duplicate IDs or floating-point rounding errors.
- **US-3 (Account Operator — Account Lookup):** As an account operator, I want to query an account by its identifier and receive a typed `AccountRecord` or a clear `ValueError` if missing, so that callers can inspect balances safely.
- **US-4 (Payment Processor — Atomic Cent Transfer):** As a payment processor, I want to execute atomic parameterized cent transfers between two distinct accounts with idempotent `tx_id` enforcement and overdraft protection, so that total ledger cents are strictly conserved and failed transfers leave zero partial mutations.

---

## 4. Functional Requirements (EARS)

### Schema & Persistence
- **REQ-1:** WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the required `accounts` and `transfers` (or ledger transaction) tables in SQLite using `CREATE TABLE IF NOT EXISTS` with integer cent columns, unique/primary key constraints on `account_id` and `tx_id`, and `CHECK` constraints where appropriate.
- **REQ-2:** WHEN any SQL statement is executed in `repository.py`, THE SYSTEM SHALL use parameterized SQL placeholders (`?`) and SHALL NOT interpolate values directly into SQL strings.

### Account Creation & Retrieval
- **REQ-3:** WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id`, an integer `initial_cents >= 0`, and an unused `account_id`, THE SYSTEM SHALL persist the account and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-4:** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, `initial_cents < 0`, or an already-existing `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError` without mutating the database.
- **REQ-5:** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return `AccountRecord(account_id=account_id, balance_cents=...)`.
- **REQ-6:** WHEN `get_account(conn, account_id)` is called for an unknown or empty `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Atomic Transfers
- **REQ-7:** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with a non-empty unique `tx_id`, distinct existing `sender_id` and `recipient_id`, `amount_cents > 0`, and `sender_balance >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-8:** WHEN `transfer_cents` is called with `amount_cents <= 0`, an empty `tx_id`, `sender_id == recipient_id` (self-transfer), an unknown `sender_id` or `recipient_id`, a duplicate `tx_id`, or `amount_cents > sender_balance` (overdraft), THE SYSTEM SHALL raise a descriptive `ValueError` and roll back any transaction so no partial mutations occur.
- **REQ-9:** WHEN `contracts.py` or `repository.py` performs monetary calculations, THE SYSTEM SHALL use exact `int` arithmetic and SHALL NOT use `float`.

---

## 5. Acceptance Scenarios

#### Scenario: Initialize ledger schema idempotently
- **GIVEN** an open `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called once and then called a second time
- **THEN** both calls succeed without error and the ledger tables exist.

#### Scenario: Create and retrieve a valid account
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct-1", 500)` is called followed by `get_account(conn, "acct-1")`
- **THEN** both return `AccountRecord(account_id="acct-1", balance_cents=500)`.

#### Scenario: Reject invalid account creation
- **GIVEN** an initialized ledger database containing `acct-1` with balance `500`
- **WHEN** `create_account` is called with `""` (empty `account_id`), `initial_cents=-1`, or duplicate `"acct-1"`
- **THEN** a `ValueError` is raised in each case and `acct-1` remains unchanged at `500` cents.

#### Scenario: Reject lookup of unknown account
- **GIVEN** an initialized ledger database
- **WHEN** `get_account(conn, "nonexistent")` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Execute a valid atomic transfer
- **GIVEN** `sender` with `1000` cents and `recipient` with `250` cents
- **WHEN** `transfer_cents(conn, "tx-001", "sender", "recipient", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)` and subsequent `get_account` calls reflect `600` and `650` cents.

#### Scenario: Reject invalid or overdraft transfer with zero partial mutations
- **GIVEN** `sender` with `300` cents, `recipient` with `200` cents, and an existing transfer `tx-001`
- **WHEN** `transfer_cents` is called with `amount_cents <= 0`, `sender_id == recipient_id`, an unknown `sender_id` or `recipient_id`, duplicate `tx_id="tx-001"`, or `amount_cents=301` (overdraft)
- **THEN** a `ValueError` is raised and `sender` remains at `300` cents and `recipient` remains at `200` cents.
