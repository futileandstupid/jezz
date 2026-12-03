# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview

`ledger_store` is a Python 3.14 package providing an atomic, integer-exact financial ledger backed by SQLite. All monetary values are represented strictly as integer cents (`int`), never floating-point (`float`), ensuring exact conservation of funds across all transfers. All SQL statements use parameterized placeholders (`?`), and all domain failures raise descriptive `ValueError` exceptions without partial state mutations.

### Package & File Layout
- `src/ledger_store/contracts.py`: Pydantic v2 data models (`AccountRecord`, `TransferReceipt`).
- `src/ledger_store/repository.py`: SQLite schema initialization and ledger persistence operations.
- `tests/test_ledger_store.py`: `pytest` unit test suite covering normal flows, edge cases, and atomicity guarantees.

---

## 2. Public Module, Type, and Function Signatures

### `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel, ConfigDict

class AccountRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int

class TransferReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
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

- **US-1 (Ledger Operator):** As a ledger operator, I want to initialize the SQLite ledger schema and create accounts with non-negative integer cent balances, so that customer accounts are persisted safely with strict validation.
- **US-2 (Payment Service Integrator):** As a payment service integrator, I want to query account balances and execute atomic cent transfers between distinct accounts with idempotent transaction IDs, so that concurrent or retried transfers never duplicate debits or leave partial mutations.
- **US-3 (Financial Auditor):** As a financial auditor, I want every transfer to conserve total integer cents, reject overdrafts and non-positive amounts, and use parameterized SQL queries, so that ledger invariants and security boundaries cannot be violated.

---

## 4. EARS Requirements

### 4.1 Schema & Data Modeling
- **REQ-1:** WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL idempotently create the required SQLite tables (`accounts` and `transfers` or equivalent normalized ledger tables) with primary/unique constraints on `account_id` and `tx_id` and integer types for cent columns.
- **REQ-2:** WHEN `AccountRecord` or `TransferReceipt` is instantiated, THE SYSTEM SHALL validate field types using `pydantic.BaseModel` and reject unexpected fields.
- **REQ-3:** WHERE monetary amounts or balances are stored or computed, THE SYSTEM SHALL use exact Python `int` and SQLite `INTEGER` arithmetic without `float`.

### 4.2 Account Creation & Retrieval
- **REQ-4:** WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL persist the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-5:** IF `account_id` is empty or whitespace-only when calling `create_account`, THEN THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-6:** IF `initial_cents < 0` when calling `create_account`, THEN THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-7:** IF `account_id` already exists when calling `create_account`, THEN THE SYSTEM SHALL raise `ValueError` without modifying the existing account.
- **REQ-8:** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return `AccountRecord` reflecting the current persisted `balance_cents`.
- **REQ-9:** IF `account_id` is unknown (or empty) when calling `get_account`, THEN THE SYSTEM SHALL raise `ValueError`.

### 4.3 Atomic Transfers
- **REQ-10:** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid, distinct existing accounts, a fresh non-empty `tx_id`, `amount_cents > 0`, and `sender.balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-11:** IF `tx_id` is empty or whitespace-only, THEN THE SYSTEM SHALL raise `ValueError` without mutating balances.
- **REQ-12:** IF `amount_cents <= 0`, THEN THE SYSTEM SHALL raise `ValueError` without mutating balances.
- **REQ-13:** IF `sender_id == recipient_id`, THEN THE SYSTEM SHALL raise `ValueError` without mutating balances.
- **REQ-14:** IF either `sender_id` or `recipient_id` does not exist, THEN THE SYSTEM SHALL raise `ValueError` without mutating any account or recording the transfer.
- **REQ-15:** IF `tx_id` has already been recorded, THEN THE SYSTEM SHALL raise `ValueError` without mutating any account balances.
- **REQ-16:** IF `sender.balance_cents < amount_cents` (overdraft), THEN THE SYSTEM SHALL raise `ValueError` without mutating either account or recording `tx_id`.
- **REQ-17:** IF any SQL or validation error occurs mid-transfer, THE SYSTEM SHALL roll back the transaction so zero partial mutations are persisted.

---

## 5. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- **GIVEN** an open `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called twice in succession
- **THEN** both calls succeed without error and the ledger tables exist

#### Scenario: Create and retrieve an account
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct-1", 1500)` is called followed by `get_account(conn, "acct-1")`
- **THEN** both return `AccountRecord(account_id="acct-1", balance_cents=1500)`

#### Scenario: Reject empty account_id on creation
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "", 100)` or `create_account(conn, "   ", 100)` is called
- **THEN** `ValueError` is raised and no row is inserted

#### Scenario: Reject negative initial balance
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct-neg", -1)` is called
- **THEN** `ValueError` is raised and `get_account(conn, "acct-neg")` raises `ValueError`

#### Scenario: Reject duplicate account creation
- **GIVEN** an existing account `"acct-dup"` with balance `500`
- **WHEN** `create_account(conn, "acct-dup", 900)` is called
- **THEN** `ValueError` is raised and `"acct-dup"` retains `balance_cents == 500`

#### Scenario: Reject unknown account lookup
- **GIVEN** an initialized ledger database without `"missing"`
- **WHEN** `get_account(conn, "missing")` is called
- **THEN** `ValueError` is raised

#### Scenario: Execute valid atomic transfer and conserve cents
- **GIVEN** account `"alice"` with `1000` cents and `"bob"` with `250` cents
- **WHEN** `transfer_cents(conn, "tx-1", "alice", "bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-1", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)` and total system cents remain `1250`

#### Scenario: Reject non-positive transfer amount
- **GIVEN** accounts `"alice"` (`1000`) and `"bob"` (`250`)
- **WHEN** `transfer_cents(conn, "tx-zero", "alice", "bob", 0)` or `transfer_cents(conn, "tx-neg", "alice", "bob", -50)` is called
- **THEN** `ValueError` is raised and both balances remain unchanged

#### Scenario: Reject self-transfer
- **GIVEN** account `"alice"` with `1000` cents
- **WHEN** `transfer_cents(conn, "tx-self", "alice", "alice", 100)` is called
- **THEN** `ValueError` is raised and `"alice"` retains `1000` cents

#### Scenario: Reject transfer involving unknown account without partial mutation
- **GIVEN** account `"alice"` with `1000` cents and no `"ghost"` account
- **WHEN** `transfer_cents(conn, "tx-unknown", "alice", "ghost", 100)` is called
- **THEN** `ValueError` is raised, `"alice"` retains `1000` cents, and `"tx-unknown"` is not recorded

#### Scenario: Reject duplicate tx_id
- **GIVEN** a completed transfer with `tx_id="tx-1"` from `"alice"` to `"bob"`
- **WHEN** `transfer_cents(conn, "tx-1", "alice", "bob", 100)` is called again
- **THEN** `ValueError` is raised and balances are not modified a second time

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** account `"alice"` with `300` cents and `"bob"` with `250` cents
- **WHEN** `transfer_cents(conn, "tx-over", "alice", "bob", 301)` is called
- **THEN** `ValueError` is raised, `"alice"` retains `300` cents, `"bob"` retains `250` cents, and `"tx-over"` is not recorded
