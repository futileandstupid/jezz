# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview

`ledger_store` is a Python 3.14 SQLite-backed financial ledger package that manages monetary accounts and atomic cent-denominated transfers. All monetary amounts are represented strictly as exact integers (`int`) in cents to conserve value without floating-point precision loss, all SQL statements use parameterized `?` placeholders, and all invalid operations raise descriptive `ValueError` exceptions without leaving partial database mutations.

## 2. Package Layout & Public API Signatures

### 2.1 Package Paths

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
    conn: sqlite3.Connection, account_id: str, initial_cents: int
) -> AccountRecord: ...
def get_account(
    conn: sqlite3.Connection, account_id: str
) -> AccountRecord: ...
def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt: ...
```

## 3. Persona User Stories

### US-1: Schema Initialization
As a ledger platform engineer, I want to initialize the SQLite ledger schema idempotently on a database connection, so that account and transfer tables with integrity constraints are ready before any ledger operations execute.

### US-2: Account Creation
As a treasury service developer, I want to create accounts with a unique identifier and a non-negative integer cent balance, so that every account starts in a valid, auditable state.

### US-3: Account Lookup
As a reporting service developer, I want to fetch an account's current state by `account_id`, so that I can inspect exact cent balances and receive a clear error for nonexistent accounts.

### US-4: Atomic Fund Transfer
As a payments engineer, I want to execute atomic, idempotent-checked transfers between two distinct accounts in exact integer cents, so that total ledger cents are strictly conserved and invalid transfers never leave partial mutations.

### US-5: Security & Input Integrity
As a security engineer, I want all SQL queries parameterized and all contract models to reject unexpected fields, so that SQL injection and malformed payload attacks are prevented.

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Schema Management
- **REQ-001**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the accounts and transfers tables if they do not already exist, enforcing unique `account_id`, non-negative account balances, unique `tx_id`, and positive transfer amounts.
- **REQ-002**: WHEN `init_ledger_schema(conn)` is called multiple times on the same SQLite connection, THE SYSTEM SHALL succeed idempotently without erasing or corrupting existing records.

### 4.2 Account Creation
- **REQ-003**: WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL persist the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-004**: WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-005**: WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` or a non-integer value (including `bool` or `float`), THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-006**: WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists, THE SYSTEM SHALL raise `ValueError` without altering the existing account balance.

### 4.3 Account Retrieval
- **REQ-007**: WHEN `get_account(conn, account_id)` is called with an existing `account_id`, THE SYSTEM SHALL query the database using parameterized SQL (`?`) and return `AccountRecord(account_id=..., balance_cents=...)`.
- **REQ-008**: WHEN `get_account(conn, account_id)` is called with an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.

### 4.4 Atomic Transfers
- **REQ-009**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid distinct existing accounts, a unique non-empty `tx_id`, and `0 < amount_cents <= sender_balance_cents`, THE SYSTEM SHALL atomically debit `sender_id`, credit `recipient_id`, record the transfer with `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-010**: WHEN `transfer_cents` is called with `amount_cents <= 0` or a non-integer value (including `bool` or `float`), THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-011**: WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-012**: WHEN `transfer_cents` is called with an empty `tx_id`, empty `sender_id`, or empty `recipient_id`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-013**: WHEN `transfer_cents` is called where `sender_id` or `recipient_id` does not exist, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-014**: WHEN `transfer_cents` is called with a `tx_id` that has already been recorded, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-015**: WHEN `transfer_cents` is called with `amount_cents` exceeding the sender's current `balance_cents`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-016**: WHEN any error occurs during `transfer_cents`, THE SYSTEM SHALL roll back the SQLite transaction completely so that zero partial mutations are committed and the sum of all account balances remains strictly conserved.

### 4.5 Security, Modeling & Arithmetic Constraints
- **REQ-017**: WHEN executing any SQL statement in `src/ledger_store/repository.py`, THE SYSTEM SHALL use SQLite `?` parameter placeholders exclusively and never interpolate user-supplied strings into SQL.
- **REQ-018**: WHEN validating `AccountRecord` or `TransferReceipt`, THE SYSTEM SHALL use `pydantic.BaseModel` with `extra="forbid"` so unexpected fields are rejected.
- **REQ-019**: WHEN computing balances or transfer amounts, THE SYSTEM SHALL use exact Python `int` arithmetic exclusively and never convert monetary values to `float`.

## 5. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- GIVEN an open SQLite connection `conn`
- WHEN `init_ledger_schema(conn)` is called twice in succession
- THEN both calls succeed without error and the ledger tables are ready for account and transfer operations

#### Scenario: Create and retrieve an account
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "acct-alice", 10000)` is called and then `get_account(conn, "acct-alice")` is called
- THEN both return `AccountRecord(account_id="acct-alice", balance_cents=10000)`

#### Scenario: Create account with zero initial balance
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "acct-zero", 0)` is called
- THEN it returns `AccountRecord(account_id="acct-zero", balance_cents=0)`

#### Scenario: Reject invalid account creation inputs
- GIVEN an initialized ledger database containing `"acct-alice"` with `500` cents
- WHEN `create_account` is called with an empty/whitespace `account_id`, a negative `initial_cents` (`-1`), or duplicate `account_id` (`"acct-alice"`)
- THEN each call raises `ValueError` and `get_account(conn, "acct-alice").balance_cents` remains `500`

#### Scenario: Reject lookup of unknown account
- GIVEN an initialized ledger database
- WHEN `get_account(conn, "acct-missing")` is called
- THEN `ValueError` is raised

#### Scenario: Execute valid atomic transfer conserving total cents
- GIVEN `"acct-alice"` with `1000` cents and `"acct-bob"` with `250` cents
- WHEN `transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 400)` is called
- THEN it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- AND `get_account(conn, "acct-alice").balance_cents == 600`
- AND `get_account(conn, "acct-bob").balance_cents == 650`
- AND the sum of balances remains `1250` cents

#### Scenario: Reject non-positive transfer amount
- GIVEN `"acct-alice"` with `1000` cents and `"acct-bob"` with `250` cents
- WHEN `transfer_cents` is called with `amount_cents=0` or `amount_cents=-50`
- THEN `ValueError` is raised and both account balances remain `1000` and `250`

#### Scenario: Reject self-transfer
- GIVEN `"acct-alice"` with `1000` cents
- WHEN `transfer_cents(conn, "tx-self", "acct-alice", "acct-alice", 100)` is called
- THEN `ValueError` is raised and `"acct-alice"` remains at `1000` cents

#### Scenario: Reject transfer involving unknown sender or recipient
- GIVEN `"acct-alice"` with `1000` cents and no `"acct-ghost"`
- WHEN `transfer_cents` is called from `"acct-alice"` to `"acct-ghost"` or from `"acct-ghost"` to `"acct-alice"`
- THEN `ValueError` is raised and `"acct-alice"` remains at `1000` cents with no transfer recorded

#### Scenario: Reject duplicate transaction identifier
- GIVEN a completed transfer `"tx-dup"` of `100` cents from `"acct-alice"` (`1000` -> `900`) to `"acct-bob"` (`250` -> `350`)
- WHEN `transfer_cents(conn, "tx-dup", "acct-alice", "acct-bob", 100)` is called again
- THEN `ValueError` is raised and balances remain `900` and `350`

#### Scenario: Reject overdraft without partial mutation
- GIVEN `"acct-alice"` with `300` cents and `"acct-bob"` with `250` cents
- WHEN `transfer_cents(conn, "tx-overdraft", "acct-alice", "acct-bob", 301)` is called
- THEN `ValueError` is raised, `"acct-alice"` remains `300` cents, `"acct-bob"` remains `250` cents, and `"tx-overdraft"` is not persisted

#### Scenario: SQL injection strings are treated strictly as literal identifiers
- GIVEN an initialized ledger database
- WHEN `create_account(conn, "acct'; DROP TABLE accounts; --", 100)` and `get_account(conn, "acct'; DROP TABLE accounts; --")` are called
- THEN the account is stored and retrieved literally without executing injected SQL and existing tables remain intact

#### Scenario: Pydantic models reject unexpected fields
- GIVEN `AccountRecord` and `TransferReceipt` models
- WHEN instantiated with an unexpected extra keyword argument
- THEN Pydantic raises `ValidationError`
