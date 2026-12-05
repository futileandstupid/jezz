# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview

`ledger_store` is a Python 3.14 SQLite-backed financial ledger package that manages account balances and atomic cent-denominated transfers. All monetary values are represented strictly as exact integer cents (`int`), never floating-point numbers, guaranteeing exact conservation of funds across every transaction. All SQL statements use parameterized `?` placeholders, and all domain records are validated with `pydantic.BaseModel`.

## 2. Package Layout & Public API Contracts

### 2.1 File Paths
- `src/ledger_store/__init__.py`
- `src/ledger_store/contracts.py`
- `src/ledger_store/repository.py`
- `tests/test_ledger_store.py`

### 2.2 Public Data Contracts (`src/ledger_store/contracts.py`)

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

### 2.3 Public Repository Signatures (`src/ledger_store/repository.py`)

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

### Story 1: Ledger Schema Initialization
As a backend platform engineer, I want to initialize the SQLite ledger schema idempotently on a database connection, so that accounts and transfer records are stored with relational integrity constraints before any ledger operations run.

### Story 2: Account Creation & Balance Retrieval
As a ledger service operator, I want to create accounts with validated non-negative integer cent balances and retrieve current account records by ID, so that every account starts in a valid state and balances can be queried reliably.

### Story 3: Atomic Cent Transfers
As a financial application developer, I want to transfer exact integer cents between two distinct accounts under a unique transaction ID atomically, so that total ledger cents are strictly conserved and invalid or failing transfers leave zero partial mutations.

### Story 4: Security, Validation, & Fault Handling
As a security-focused systems engineer, I want all SQL queries parameterized with `?`, unexpected model fields rejected, and invalid inputs rejected with descriptive `ValueError` exceptions, so that the ledger is immune to SQL injection, malformed payloads, and silent data corruption.

## 4. EARS Requirements

### 4.1 Schema Management
- **REQ-001**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the `accounts` table (storing unique non-empty `account_id` and non-negative integer `balance_cents`) and the `transfers` table (storing unique non-empty `tx_id`, `sender_id`, `recipient_id`, and positive integer `amount_cents`) using `CREATE TABLE IF NOT EXISTS`.
- **REQ-002**: WHEN `init_ledger_schema(conn)` is invoked multiple times on the same `sqlite3.Connection`, THE SYSTEM SHALL succeed idempotently without erasing or corrupting existing rows.

### 4.2 Account Lifecycle
- **REQ-003**: WHEN `create_account(conn, account_id, initial_cents)` is called with a valid non-empty `account_id` and an exact integer `initial_cents >= 0`, THE SYSTEM SHALL insert the account using parameterized SQL (`?`), commit the transaction, and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-004**: WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError` without modifying the database.
- **REQ-005**: WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` or a non-integer value (such as `bool` or `float`), THE SYSTEM SHALL raise a descriptive `ValueError` without modifying the database.
- **REQ-006**: WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists, THE SYSTEM SHALL raise a descriptive `ValueError` without modifying the existing account balance.
- **REQ-007**: WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL query using parameterized SQL (`?`) and return an `AccountRecord` reflecting the current `balance_cents`.
- **REQ-008**: WHEN `get_account(conn, account_id)` is called with an empty or unknown `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Atomic Transfers
- **REQ-009**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid distinct accounts, a unique non-empty `tx_id`, an exact integer `amount_cents > 0`, and `sender.balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id` in `transfers`, commit, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-010**: WHEN `transfer_cents` is called with `amount_cents <= 0` or a non-integer value (such as `bool` or `float`), THE SYSTEM SHALL raise a descriptive `ValueError` without mutating any table.
- **REQ-011**: WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise a descriptive `ValueError` rejecting self-transfers without mutating any table.
- **REQ-012**: WHEN `transfer_cents` is called with an empty or whitespace-only `tx_id`, `sender_id`, or `recipient_id`, THE SYSTEM SHALL raise a descriptive `ValueError` without mutating any table.
- **REQ-013**: WHEN `transfer_cents` is called with an unknown `sender_id` or unknown `recipient_id`, THE SYSTEM SHALL raise a descriptive `ValueError` and roll back any uncommitted changes.
- **REQ-014**: WHEN `transfer_cents` is called with a `tx_id` that already exists in `transfers`, THE SYSTEM SHALL raise a descriptive `ValueError` and leave all account balances unchanged.
- **REQ-015**: WHEN `transfer_cents` is called with `amount_cents` greater than the sender's current `balance_cents`, THE SYSTEM SHALL raise a descriptive `ValueError` (overdraft rejection) and leave sender balance, recipient balance, and `transfers` unchanged.
- **REQ-016**: WHEN any database error or validation failure occurs midway through `transfer_cents`, THE SYSTEM SHALL roll back the entire transaction so no partial debit, partial credit, or orphan transfer record persists, strictly conserving total ledger cents.

### 4.4 Security, Typing, & Data Modeling
- **REQ-017**: WHEN constructing `AccountRecord` or `TransferReceipt` from input data containing unexpected/extra fields, THE SYSTEM SHALL reject the payload via Pydantic validation (`extra="forbid"`).
- **REQ-018**: WHEN executing any SQL query or DML statement in `repository.py`, THE SYSTEM SHALL use parameterized `?` placeholders and never interpolate user-supplied values into SQL strings.
- **REQ-019**: WHEN performing all balance updates and checks, THE SYSTEM SHALL use exact Python `int` arithmetic and never use `float`.

## 5. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- GIVEN an open `sqlite3.Connection` to an in-memory or file-backed SQLite database
- WHEN `init_ledger_schema(conn)` is called twice in succession
- THEN both calls return `None` without error and the `accounts` and `transfers` tables exist.

#### Scenario: Create and retrieve an account with zero or positive balance
- GIVEN an initialized ledger schema
- WHEN `create_account(conn, "acct_alice", 1000)` and `create_account(conn, "acct_bob", 0)` are called
- THEN `create_account` returns `AccountRecord(account_id="acct_alice", balance_cents=1000)` and `AccountRecord(account_id="acct_bob", balance_cents=0)`
- AND `get_account(conn, "acct_alice")` returns `AccountRecord(account_id="acct_alice", balance_cents=1000)`.

#### Scenario: Reject invalid account creation inputs
- GIVEN an initialized ledger schema with existing account `"acct_alice"` (balance `500`)
- WHEN `create_account` is called with `account_id=""`, `account_id="   "`, `initial_cents=-1`, or duplicate `account_id="acct_alice"`
- THEN each call raises `ValueError`
- AND `get_account(conn, "acct_alice").balance_cents` remains `500`.

#### Scenario: Reject lookup of unknown account
- GIVEN an initialized ledger schema
- WHEN `get_account(conn, "acct_missing")` is called
- THEN the system raises `ValueError`.

#### Scenario: Execute valid atomic cent transfer
- GIVEN accounts `"acct_alice"` with `1000` cents and `"acct_bob"` with `250` cents
- WHEN `transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 400)` is called
- THEN the system returns `TransferReceipt(tx_id="tx_001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- AND `get_account(conn, "acct_alice").balance_cents == 600`
- AND `get_account(conn, "acct_bob").balance_cents == 650`
- AND the sum of all balances remains conserved (`1250`).

#### Scenario: Reject non-positive transfer amount
- GIVEN accounts `"acct_alice"` (`1000`) and `"acct_bob"` (`250`)
- WHEN `transfer_cents(conn, "tx_zero", "acct_alice", "acct_bob", 0)` or `transfer_cents(conn, "tx_neg", "acct_alice", "acct_bob", -50)` is called
- THEN each call raises `ValueError`
- AND balances remain `1000` and `250`.

#### Scenario: Reject self-transfer
- GIVEN account `"acct_alice"` (`1000`)
- WHEN `transfer_cents(conn, "tx_self", "acct_alice", "acct_alice", 100)` is called
- THEN the system raises `ValueError`
- AND `"acct_alice"` balance remains `1000`.

#### Scenario: Reject transfer with unknown sender or recipient without partial mutation
- GIVEN account `"acct_alice"` (`1000`) and no account `"acct_ghost"`
- WHEN `transfer_cents(conn, "tx_no_recip", "acct_alice", "acct_ghost", 100)` or `transfer_cents(conn, "tx_no_sender", "acct_ghost", "acct_alice", 100)` is called
- THEN each call raises `ValueError`
- AND `"acct_alice"` balance remains `1000` and neither `tx_id` is recorded.

#### Scenario: Reject duplicate transaction ID without partial mutation
- GIVEN accounts `"acct_alice"` (`1000`) and `"acct_bob"` (`250`) and a completed transfer `"tx_001"` of `100` cents
- WHEN `transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 100)` is called a second time
- THEN the system raises `ValueError`
- AND `"acct_alice"` remains `900` and `"acct_bob"` remains `350`.

#### Scenario: Reject overdraft without partial mutation
- GIVEN accounts `"acct_alice"` (`100`) and `"acct_bob"` (`250`)
- WHEN `transfer_cents(conn, "tx_over", "acct_alice", "acct_bob", 101)` is called
- THEN the system raises `ValueError`
- AND `"acct_alice"` remains `100`, `"acct_bob"` remains `250`, and `"tx_over"` is not persisted.

#### Scenario: Reject unexpected fields on Pydantic contracts
- GIVEN dictionary payloads containing an unexpected key such as `{"account_id": "a", "balance_cents": 10, "extra": true}`
- WHEN validated via `AccountRecord.model_validate(...)` or `TransferReceipt.model_validate(...)`
- THEN Pydantic raises `ValidationError`.

#### Scenario: SQL injection attempt is safely contained
- GIVEN an initialized ledger schema with account `"acct_alice"` (`1000`)
- WHEN `get_account(conn, "acct_alice' OR '1'='1")` is called
- THEN the parameterized query treats the input as a literal account ID and raises `ValueError` without exposing or altering any rows.
