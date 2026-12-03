# Specification: SQLite Ledger Store (`ledger_store`)

## 1. Overview

The `ledger_store` package provides a deterministic, type-safe SQLite-backed financial ledger in Python 3.14. All monetary values are represented strictly as exact integer cents (`int`), never floating-point numbers (`float`). All database operations use parameterized SQL placeholders (`?`), and transfers execute atomically so that failed or invalid transfers leave zero partial mutations.

## 2. Public Package Layout & Signatures

### 2.1 Package Files
- `src/ledger_store/__init__.py`
- `src/ledger_store/contracts.py`
- `src/ledger_store/repository.py`
- `tests/test_ledger_store.py`

### 2.2 Data Contracts (`src/ledger_store/contracts.py`)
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

### 2.3 Repository Functions (`src/ledger_store/repository.py`)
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

## 3. User Stories

### US-1: Ledger Schema Initialization
As a backend engineer, I want to initialize the SQLite ledger schema idempotently on any open connection, so that accounts and transfer history tables with integrity constraints are ready before ledger operations run.

### US-2: Account Creation & Retrieval
As a ledger service operator, I want to create accounts with validated non-negative integer cent balances and retrieve current balances by account ID, so that every account starts in a valid state and can be audited accurately.

### US-3: Atomic Cent Transfers
As a payments developer, I want to transfer exact integer cents between two distinct accounts under a unique transaction ID atomically, so that total cents across accounts are strictly conserved and rejected transfers never leave partial balance changes or stray transaction records.

### US-4: Input Validation & SQL Injection Containment
As a security-conscious engineer, I want all SQL statements to use parameterized placeholders (`?`) and all invalid inputs or unexpected model fields to raise descriptive `ValueError` exceptions, so that ledger integrity is protected against malformed data and injection attacks.

## 4. EARS Requirements

### 4.1 Data Modeling & Contracts
- **REQ-001**: THE SYSTEM SHALL define `AccountRecord(BaseModel)` in `src/ledger_store/contracts.py` with fields `account_id: str` and `balance_cents: int`, forbidding unexpected extra fields.
- **REQ-002**: THE SYSTEM SHALL define `TransferReceipt(BaseModel)` in `src/ledger_store/contracts.py` with fields `tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, and `amount_cents: int`, forbidding unexpected extra fields.
- **REQ-003**: THE SYSTEM SHALL represent all monetary values as exact Python `int` cents and reject `bool` or non-`int` monetary inputs (such as `float`) with `ValueError`.

### 4.2 Schema Initialization
- **REQ-004**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL idempotently create the `accounts` table (storing unique `account_id` and non-negative integer `balance_cents`) and the `transfers` table (storing unique `tx_id`, `sender_id`, `recipient_id`, and positive integer `amount_cents`) using `CREATE TABLE IF NOT EXISTS`.
- **REQ-005**: WHEN `init_ledger_schema(conn)` is called multiple times on the same SQLite connection, THE SYSTEM SHALL succeed without error and preserve existing account and transfer rows.

### 4.3 Account Management
- **REQ-006**: WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` (after stripping whitespace or checking `account_id.strip() == ""`) and an integer `initial_cents >= 0` that does not already exist, THE SYSTEM SHALL insert the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-007**: IF `account_id` is empty or whitespace-only when calling `create_account`, THEN THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-008**: IF `initial_cents < 0` (or is not a valid integer, e.g., `bool` or `float`) when calling `create_account`, THEN THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-009**: IF `account_id` already exists when calling `create_account`, THEN THE SYSTEM SHALL raise `ValueError` without altering the existing account balance.
- **REQ-010**: WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL query using parameterized SQL (`?`) and return `AccountRecord(account_id=..., balance_cents=...)`.
- **REQ-011**: IF `account_id` does not exist (or is empty) when calling `get_account`, THEN THE SYSTEM SHALL raise `ValueError`.

### 4.4 Atomic Transfers
- **REQ-012**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with a non-empty unique `tx_id`, distinct existing `sender_id` and `recipient_id`, and integer `amount_cents > 0` where `sender.balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record the transaction `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-013**: IF `tx_id` is empty or whitespace-only when calling `transfer_cents`, THEN THE SYSTEM SHALL raise `ValueError` with no database mutations.
- **REQ-014**: IF `amount_cents <= 0` (or is not a valid integer, e.g., `bool` or `float`) when calling `transfer_cents`, THEN THE SYSTEM SHALL raise `ValueError` with no database mutations.
- **REQ-015**: IF `sender_id == recipient_id` when calling `transfer_cents`, THEN THE SYSTEM SHALL raise `ValueError` with no database mutations.
- **REQ-016**: IF `sender_id` or `recipient_id` does not exist when calling `transfer_cents`, THEN THE SYSTEM SHALL raise `ValueError` with no database mutations.
- **REQ-017**: IF `tx_id` has already been recorded when calling `transfer_cents`, THEN THE SYSTEM SHALL raise `ValueError` with no database mutations.
- **REQ-018**: IF the sender's current balance is less than `amount_cents` (overdraft) when calling `transfer_cents`, THEN THE SYSTEM SHALL raise `ValueError` with no database mutations.
- **REQ-019**: IF any failure occurs during `transfer_cents` (including database constraint errors or mid-transaction failures), THEN THE SYSTEM SHALL roll back the transaction so that neither account balance is partially updated and no transfer row is persisted.
- **REQ-020**: THE SYSTEM SHALL conserve total cents across all accounts before and after every `transfer_cents` call (whether committed or rejected).
- **REQ-021**: THE SYSTEM SHALL execute all SQL queries and statements in `src/ledger_store/repository.py` exclusively using parameterized `?` placeholders and never interpolate user-supplied identifiers or values into SQL strings.

## 5. Acceptance Scenarios

#### Scenario: Initialize ledger schema idempotently
- GIVEN an open in-memory SQLite connection `conn`
- WHEN `init_ledger_schema(conn)` is called twice in succession
- THEN both calls succeed without raising an exception and the `accounts` and `transfers` tables exist

#### Scenario: Create and retrieve an account with valid balance
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "acct-1", 1000)` is called and then `get_account(conn, "acct-1")` is called
- THEN both return `AccountRecord(account_id="acct-1", balance_cents=1000)`

#### Scenario: Create an account with zero initial balance
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "acct-zero", 0)` is called
- THEN it returns `AccountRecord(account_id="acct-zero", balance_cents=0)`

#### Scenario: Reject empty or whitespace account_id on creation
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "", 100)` or `create_account(conn, "   ", 100)` is called
- THEN `ValueError` is raised and no row is inserted into `accounts`

#### Scenario: Reject negative initial balance on creation
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "acct-neg", -1)` is called
- THEN `ValueError` is raised and no row is inserted into `accounts`

#### Scenario: Reject duplicate account creation
- GIVEN an existing account `"acct-1"` with balance `500`
- WHEN `create_account(conn, "acct-1", 900)` is called
- THEN `ValueError` is raised and `get_account(conn, "acct-1").balance_cents` remains `500`

#### Scenario: Reject retrieving an unknown account
- GIVEN an initialized ledger database without account `"missing"`
- WHEN `get_account(conn, "missing")` is called
- THEN `ValueError` is raised

#### Scenario: Execute a valid atomic transfer
- GIVEN account `"alice"` with `1000` cents and account `"bob"` with `250` cents
- WHEN `transfer_cents(conn, "tx-001", "alice", "bob", 400)` is called
- THEN it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- AND `get_account(conn, "alice").balance_cents == 600` and `get_account(conn, "bob").balance_cents == 650`

#### Scenario: Reject non-positive transfer amount
- GIVEN account `"alice"` with `1000` cents and account `"bob"` with `250` cents
- WHEN `transfer_cents(conn, "tx-zero", "alice", "bob", 0)` or `transfer_cents(conn, "tx-neg", "alice", "bob", -50)` is called
- THEN `ValueError` is raised and both account balances remain unchanged

#### Scenario: Reject self-transfer
- GIVEN account `"alice"` with `1000` cents
- WHEN `transfer_cents(conn, "tx-self", "alice", "alice", 100)` is called
- THEN `ValueError` is raised and `"alice"` balance remains `1000`

#### Scenario: Reject transfer with unknown sender or recipient
- GIVEN account `"alice"` with `1000` cents and no account `"ghost"`
- WHEN `transfer_cents(conn, "tx-u1", "ghost", "alice", 100)` or `transfer_cents(conn, "tx-u2", "alice", "ghost", 100)` is called
- THEN `ValueError` is raised and `"alice"` balance remains `1000`

#### Scenario: Reject duplicate tx_id without partial mutation
- GIVEN a completed transfer `"tx-dup"` of `100` cents from `"alice"` (balance `900`) to `"bob"` (balance `350`)
- WHEN `transfer_cents(conn, "tx-dup", "alice", "bob", 100)` is called again
- THEN `ValueError` is raised and balances remain `900` and `350`

#### Scenario: Reject overdraft without partial mutation
- GIVEN account `"alice"` with `100` cents and account `"bob"` with `200` cents
- WHEN `transfer_cents(conn, "tx-over", "alice", "bob", 101)` is called
- THEN `ValueError` is raised, `"alice"` remains `100`, `"bob"` remains `200`, and `"tx-over"` is not recorded so a subsequent valid transfer using `"tx-over"` for `50` cents succeeds

#### Scenario: Parameterized SQL resists SQL injection payloads
- GIVEN an initialized ledger database
- WHEN an account is created and queried with `account_id = "a'); DROP TABLE accounts; --"`
- THEN the account is safely stored and retrieved literally without executing injected SQL

#### Scenario: Contract models reject unexpected extra fields
- GIVEN `AccountRecord` and `TransferReceipt` Pydantic models
- WHEN instantiated with an unexpected extra keyword argument
- THEN `pydantic.ValidationError` is raised
