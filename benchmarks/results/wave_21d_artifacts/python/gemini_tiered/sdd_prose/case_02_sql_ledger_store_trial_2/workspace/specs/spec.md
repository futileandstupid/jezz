# Specification: SQLite Ledger Store (`ledger_store`)

## 1. Overview & Scope

This specification defines the `ledger_store` Python 3.14 package, an atomic, SQLite-backed integer-cent financial ledger. It provides strongly typed Pydantic data contracts and a repository layer enforcing exact integer arithmetic, parameterized SQL queries, transactional atomicity, and descriptive `ValueError` diagnostics on invalid operations.

### Package & File Layout

- `src/ledger_store/__init__.py` (package marker / optional re-exports)
- `src/ledger_store/contracts.py` — Pydantic `BaseModel` data contracts
- `src/ledger_store/repository.py` — SQLite schema initialization and ledger persistence operations
- `tests/test_ledger_store.py` — `pytest` unit test suite covering normal flows, error cases, and atomicity guarantees

---

## 2. Public Module, Type, and Function Signatures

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

- Both models MUST enforce strict field validation (rejecting unexpected extra fields via `ConfigDict(extra="forbid")` and disallowing floating-point values for integer cent fields).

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

### US-1: Schema Initialization
**As a** backend platform engineer,
**I want** to initialize the SQLite ledger schema idempotently on a provided `sqlite3.Connection`,
**so that** the application can safely bootstrap accounts and transfer tables on startup without corrupting existing data.

### US-2: Account Provisioning
**As a** ledger service operator,
**I want** to create accounts with a unique non-empty `account_id` and a non-negative integer `initial_cents` balance,
**so that** customer accounts start in a valid, auditable state and invalid or duplicate account creations are rejected.

### US-3: Account Lookup
**As a** downstream billing service,
**I want** to retrieve an `AccountRecord` by `account_id`,
**so that** I can inspect exact integer-cent balances and receive a clear error if an account does not exist.

### US-4: Atomic Integer-Cent Transfers
**As a** payments engineer,
**I want** to execute atomic transfers between two distinct accounts identified by a unique `tx_id`,
**so that** total cents are strictly conserved, duplicate transactions and overdrafts are rejected, and failed transfers leave zero partial mutations in the database.

---

## 4. EARS Functional & Non-Functional Requirements

### Schema & Persistence
- **REQ-1 (Schema Creation):** WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the required `accounts` and `transfers` tables (using `CREATE TABLE IF NOT EXISTS`) with primary key constraints on `account_id` and `tx_id`, integer columns for cent amounts, and foreign key/integrity constraints where applicable.
- **REQ-2 (Parameterized SQL):** THE SYSTEM SHALL execute all SQL statements containing dynamic values exclusively using parameterized SQLite placeholders (`?`) and SHALL NEVER interpolate values via string formatting.
- **REQ-3 (Exact Integer Arithmetic):** THE SYSTEM SHALL represent and compute all monetary amounts strictly as Python `int` cents and SQLite `INTEGER` values and SHALL NEVER use `float` arithmetic.

### Account Management
- **REQ-4 (Account Creation):** WHEN `create_account(conn, account_id, initial_cents)` is called with a valid non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL persist the account atomically and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-5 (Empty Account ID Rejection):** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-6 (Negative Initial Balance Rejection):** WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` (or a non-integer/bool value), THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-7 (Duplicate Account Rejection):** WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists, THE SYSTEM SHALL raise `ValueError` without modifying the existing account.
- **REQ-8 (Account Retrieval):** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return the corresponding `AccountRecord` with its exact current `balance_cents`.
- **REQ-9 (Unknown Account Lookup Rejection):** WHEN `get_account(conn, account_id)` is called for an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.

### Atomic Transfers
- **REQ-10 (Valid Atomic Transfer):** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with a unique non-empty `tx_id`, two distinct existing accounts, and `0 < amount_cents <= sender.balance_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record the transfer under `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-11 (Cent Conservation):** WHEN a transfer succeeds, THE SYSTEM SHALL conserve total cents such that `(sender_balance_before + recipient_balance_before) == (sender_balance_after + recipient_balance_after)`.
- **REQ-12 (Non-Positive Amount Rejection):** WHEN `transfer_cents` is called with `amount_cents <= 0` (or a non-integer/bool value), THE SYSTEM SHALL raise `ValueError` without mutating any table.
- **REQ-13 (Empty Identifier Rejection):** WHEN `transfer_cents` is called with an empty or whitespace-only `tx_id`, `sender_id`, or `recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any table.
- **REQ-14 (Self-Transfer Rejection):** WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any table.
- **REQ-15 (Unknown Account Transfer Rejection):** WHEN `transfer_cents` is called where either `sender_id` or `recipient_id` does not exist, THE SYSTEM SHALL raise `ValueError` without mutating any table.
- **REQ-16 (Duplicate Transaction Rejection):** WHEN `transfer_cents` is called with a `tx_id` that has already been committed, THE SYSTEM SHALL raise `ValueError` without mutating either account's balance.
- **REQ-17 (Overdraft Rejection):** WHEN `transfer_cents` is called with `amount_cents > sender.balance_cents`, THE SYSTEM SHALL raise `ValueError` without mutating either account's balance or recording the transaction.
- **REQ-18 (No Partial Mutations / Atomicity):** IF any error occurs during `transfer_cents` (validation failure, constraint violation, or database error), THEN THE SYSTEM SHALL roll back the transaction so that neither account balance nor the transfer log is partially modified.

---

## 5. Acceptance Scenarios

#### Scenario: Idempotent schema initialization
- **GIVEN** an open in-memory or file-backed `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called twice in succession
- **THEN** both calls succeed without error and the `accounts` and `transfers` tables exist.

#### Scenario: Create and retrieve an account
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct_alice", 10000)` is called and then `get_account(conn, "acct_alice")` is called
- **THEN** both return `AccountRecord(account_id="acct_alice", balance_cents=10000)`.

#### Scenario: Create an account with zero initial balance
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct_zero", 0)` is called
- **THEN** it succeeds and returns `AccountRecord(account_id="acct_zero", balance_cents=0)`.

#### Scenario: Reject empty or whitespace-only account ID on creation
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "", 100)` or `create_account(conn, "   ", 100)` is called
- **THEN** `ValueError` is raised and no row is inserted into `accounts`.

#### Scenario: Reject negative initial balance on creation
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct_neg", -1)` is called
- **THEN** `ValueError` is raised and no row is inserted into `accounts`.

#### Scenario: Reject duplicate account creation
- **GIVEN** an account `"acct_alice"` already exists with balance `500`
- **WHEN** `create_account(conn, "acct_alice", 1000)` is called
- **THEN** `ValueError` is raised and `get_account(conn, "acct_alice").balance_cents` remains `500`.

#### Scenario: Reject lookup of an unknown account
- **GIVEN** an initialized ledger database with no account `"acct_missing"`
- **WHEN** `get_account(conn, "acct_missing")` is called
- **THEN** `ValueError` is raised.

#### Scenario: Execute a valid atomic transfer and conserve cents
- **GIVEN** `"acct_alice"` has balance `1000` cents and `"acct_bob"` has balance `250` cents
- **WHEN** `transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx_001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- **AND** `get_account(conn, "acct_alice").balance_cents == 600`
- **AND** `get_account(conn, "acct_bob").balance_cents == 650`
- **AND** total cents remain `1250`.

#### Scenario: Reject non-positive transfer amounts
- **GIVEN** `"acct_alice"` (balance `1000`) and `"acct_bob"` (balance `250`)
- **WHEN** `transfer_cents(conn, "tx_zero", "acct_alice", "acct_bob", 0)` or `transfer_cents(conn, "tx_neg", "acct_alice", "acct_bob", -50)` is called
- **THEN** `ValueError` is raised and both account balances remain unchanged.

#### Scenario: Reject self-transfer
- **GIVEN** `"acct_alice"` has balance `1000`
- **WHEN** `transfer_cents(conn, "tx_self", "acct_alice", "acct_alice", 100)` is called
- **THEN** `ValueError` is raised and `"acct_alice"` balance remains `1000`.

#### Scenario: Reject transfer involving an unknown sender or recipient
- **GIVEN** `"acct_alice"` has balance `1000` and `"acct_unknown"` does not exist
- **WHEN** `transfer_cents(conn, "tx_u1", "acct_alice", "acct_unknown", 100)` or `transfer_cents(conn, "tx_u2", "acct_unknown", "acct_alice", 100)` is called
- **THEN** `ValueError` is raised and `"acct_alice"` balance remains `1000` with no transfer recorded.

#### Scenario: Reject duplicate transaction ID without partial mutation
- **GIVEN** `"tx_001"` has already been committed transferring `400` from `"acct_alice"` (now `600`) to `"acct_bob"` (now `650`)
- **WHEN** `transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 100)` is called
- **THEN** `ValueError` is raised and balances remain `600` and `650`.

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** `"acct_alice"` has balance `500` and `"acct_bob"` has balance `200`
- **WHEN** `transfer_cents(conn, "tx_overdraft", "acct_alice", "acct_bob", 501)` is called
- **THEN** `ValueError` is raised, `"acct_alice"` balance remains `500`, `"acct_bob"` balance remains `200`, and `"tx_overdraft"` is not persisted.

#### Scenario: Parameterized query safety against SQL injection payloads
- **GIVEN** an initialized ledger database
- **WHEN** an account ID or `tx_id` containing SQL metacharacters such as `"alice'; DROP TABLE accounts; --"` is passed to `create_account`, `get_account`, or `transfer_cents`
- **THEN** the value is treated strictly as literal data via `?` placeholders and the `accounts` table remains intact.
