# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview & Scope

This specification defines the `ledger_store` Python 3.14 package, providing a strongly typed, atomic SQLite ledger for integer-cent account balances and peer-to-peer transfers.

### Package & File Layout
- `src/ledger_store/__init__.py` (package marker / optional re-exports)
- `src/ledger_store/contracts.py` (Pydantic data contracts)
- `src/ledger_store/repository.py` (SQLite schema initialization and atomic ledger operations)
- `tests/test_ledger_store.py` (`pytest` unit test suite)

### Constitutional Alignment
- **Article I (Specification Primacy):** Preserves all exact module paths, model names, field names, and function signatures.
- **Article II (Type Safety & Data Modeling):** Targets Python 3.14 with explicit type annotations and `pydantic.BaseModel` records.
- **Article III (Exact Financial & Integer Arithmetic):** Uses exact integer arithmetic (`int` cents) exclusively; floating-point arithmetic (`float`) is prohibited and total cents are strictly conserved across transfers.
- **Article IV (Security & Input Containment):** Uses parameterized SQL placeholders (`?`) for all queries and DML statements; rejects malformed inputs and unexpected model fields (`extra="forbid"`).
- **Article V (Fault Handling & Bounded Execution):** Raises descriptive `ValueError` exceptions on invalid inputs or business-rule violations without silently swallowing errors.
- **Article VI (Cohesion & Clean Control Flow):** Keeps data contracts separated from repository persistence logic.
- **Article VII (Verification & Task Completion):** Verified via `pytest` covering normal flows, atomicity, and all rejection cases.

---

## 2. Public API Signatures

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

### US-1: Ledger Schema Initialization
As a **backend service operator**, I want to initialize the SQLite ledger schema idempotently on an open database connection, so that account and transfer tables with integrity constraints are always ready before processing transactions.

### US-2: Account Provisioning
As a **ledger administrator**, I want to create accounts with a non-empty unique identifier and a non-negative integer cent balance, so that users start with an exact, validated balance and duplicate accounts are prevented.

### US-3: Account Balance Lookup
As a **financial application developer**, I want to retrieve a typed `AccountRecord` by `account_id` and receive a clear `ValueError` for unknown accounts, so that balance reads are type-safe and never return ambiguous defaults.

### US-4: Atomic Cent Transfers
As a **payments engineer**, I want to execute atomic, idempotency-keyed (`tx_id`) integer-cent transfers between two distinct accounts, so that invalid amounts, self-transfers, unknown accounts, duplicate transaction IDs, and overdrafts are rejected cleanly with zero partial mutations and strict cent conservation.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling
- **REQ-001:** WHEN an `AccountRecord` is constructed, THE SYSTEM SHALL store `account_id: str` and `balance_cents: int` and reject unexpected extra fields.
- **REQ-002:** WHEN a `TransferReceipt` is constructed, THE SYSTEM SHALL store `tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, and `amount_cents: int` and reject unexpected extra fields.

### 4.2 Schema Initialization (`init_ledger_schema`)
- **REQ-003:** WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the `accounts` table (storing unique `account_id` and non-negative integer `balance_cents`) and the `transfers` table (storing unique `tx_id`, `sender_id`, `recipient_id`, and positive integer `amount_cents`) using `CREATE TABLE IF NOT EXISTS`.
- **REQ-004:** WHEN `init_ledger_schema(conn)` is called multiple times on the same SQLite connection, THE SYSTEM SHALL complete idempotently without erasing existing account or transfer data.

### 4.3 Account Creation (`create_account`)
- **REQ-005:** WHEN `create_account(conn, account_id, initial_cents)` is called with a valid non-empty `account_id` and integer `initial_cents >= 0`, THE SYSTEM SHALL persist the account using parameterized SQL (`?`) and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-006:** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without mutating the database.
- **REQ-007:** WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` or a non-integer value (such as `float` or `bool`), THE SYSTEM SHALL raise `ValueError` without mutating the database.
- **REQ-008:** WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists, THE SYSTEM SHALL raise `ValueError` without altering the existing account balance.

### 4.4 Account Retrieval (`get_account`)
- **REQ-009:** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL query using parameterized SQL (`?`) and return `AccountRecord(account_id=..., balance_cents=...)`.
- **REQ-010:** WHEN `get_account(conn, account_id)` is called with an empty or unknown `account_id`, THE SYSTEM SHALL raise `ValueError`.

### 4.5 Atomic Transfers (`transfer_cents`)
- **REQ-011:** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid distinct existing accounts, a unique non-empty `tx_id`, an exact integer `amount_cents > 0`, and `sender.balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record the transfer with `tx_id`, commit the transaction, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.
- **REQ-012:** WHEN `transfer_cents` executes any valid transfer, THE SYSTEM SHALL strictly conserve total integer cents (`old_sender + old_recipient == new_sender + new_recipient`) without using floating-point arithmetic.
- **REQ-013:** WHEN `transfer_cents` is called with an empty/whitespace-only `tx_id`, `sender_id`, or `recipient_id`, THE SYSTEM SHALL raise `ValueError` without partial mutations.
- **REQ-014:** WHEN `transfer_cents` is called with `amount_cents <= 0` or a non-integer value (such as `float` or `bool`), THE SYSTEM SHALL raise `ValueError` without partial mutations.
- **REQ-015:** WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` without partial mutations.
- **REQ-016:** WHEN `transfer_cents` is called with an unknown `sender_id` or unknown `recipient_id`, THE SYSTEM SHALL raise `ValueError` without partial mutations.
- **REQ-017:** WHEN `transfer_cents` is called with a `tx_id` that has already been recorded, THE SYSTEM SHALL raise `ValueError` without altering either account's balance.
- **REQ-018:** WHEN `transfer_cents` is called with `amount_cents` exceeding the sender's current `balance_cents`, THE SYSTEM SHALL raise `ValueError` and roll back so neither account balance nor the transfers table is modified.
- **REQ-019:** WHEN any SQL statement is executed in `repository.py`, THE SYSTEM SHALL bind all dynamic values using parameterized `?` placeholders rather than string interpolation or concatenation.

---

## 5. Acceptance Scenarios

#### Scenario: Idempotent schema initialization
- **GIVEN** a fresh in-memory SQLite connection `conn`
- **WHEN** `init_ledger_schema(conn)` is called twice in succession
- **THEN** both calls succeed without error and the `accounts` and `transfers` tables exist

#### Scenario: Create account with valid initial balance
- **GIVEN** an initialized SQLite ledger connection
- **WHEN** `create_account(conn, "alice", 1000)` is called
- **THEN** it returns `AccountRecord(account_id="alice", balance_cents=1000)`
- **AND** `get_account(conn, "alice")` returns `AccountRecord(account_id="alice", balance_cents=1000)`

#### Scenario: Create account with zero initial balance
- **GIVEN** an initialized SQLite ledger connection
- **WHEN** `create_account(conn, "zero_acct", 0)` is called
- **THEN** it returns `AccountRecord(account_id="zero_acct", balance_cents=0)`

#### Scenario: Reject empty or whitespace account_id on creation
- **GIVEN** an initialized SQLite ledger connection
- **WHEN** `create_account(conn, "", 500)` or `create_account(conn, "   ", 500)` is called
- **THEN** `ValueError` is raised and no row is inserted into `accounts`

#### Scenario: Reject negative initial balance on creation
- **GIVEN** an initialized SQLite ledger connection
- **WHEN** `create_account(conn, "bob", -1)` is called
- **THEN** `ValueError` is raised and no row is inserted into `accounts`

#### Scenario: Reject duplicate account_id on creation
- **GIVEN** an existing account `"alice"` with `balance_cents=1000`
- **WHEN** `create_account(conn, "alice", 500)` is called
- **THEN** `ValueError` is raised and `get_account(conn, "alice").balance_cents` remains `1000`

#### Scenario: Reject lookup of unknown account
- **GIVEN** an initialized SQLite ledger connection without account `"missing"`
- **WHEN** `get_account(conn, "missing")` is called
- **THEN** `ValueError` is raised

#### Scenario: Successful atomic transfer conserves total cents
- **GIVEN** accounts `"alice"` (`balance_cents=1000`) and `"bob"` (`balance_cents=250`)
- **WHEN** `transfer_cents(conn, "tx-001", "alice", "bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- **AND** `get_account(conn, "alice").balance_cents == 600` and `get_account(conn, "bob").balance_cents == 650`
- **AND** the sum of balances remains `1250`

#### Scenario: Reject non-positive transfer amount
- **GIVEN** accounts `"alice"` (`1000`) and `"bob"` (`250`)
- **WHEN** `transfer_cents(conn, "tx-zero", "alice", "bob", 0)` or `transfer_cents(conn, "tx-neg", "alice", "bob", -50)` is called
- **THEN** `ValueError` is raised and balances remain `1000` and `250`

#### Scenario: Reject self-transfer
- **GIVEN** account `"alice"` (`1000`)
- **WHEN** `transfer_cents(conn, "tx-self", "alice", "alice", 100)` is called
- **THEN** `ValueError` is raised and `"alice"` remains at `1000`

#### Scenario: Reject transfer with unknown sender or unknown recipient
- **GIVEN** account `"alice"` (`1000`) and no account `"ghost"`
- **WHEN** `transfer_cents(conn, "tx-u1", "ghost", "alice", 100)` or `transfer_cents(conn, "tx-u2", "alice", "ghost", 100)` is called
- **THEN** `ValueError` is raised and `"alice"` remains at `1000` with no transfer recorded

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** accounts `"alice"` (`300`) and `"bob"` (`250`)
- **WHEN** `transfer_cents(conn, "tx-over", "alice", "bob", 301)` is called
- **THEN** `ValueError` is raised
- **AND** `"alice"` remains `300`, `"bob"` remains `250`, and `"tx-over"` is not recorded

#### Scenario: Reject duplicate tx_id without partial mutation
- **GIVEN** a completed transfer `tx_id="tx-dup"` from `"alice"` (`1000` -> `800`) to `"bob"` (`200` -> `400`)
- **WHEN** `transfer_cents(conn, "tx-dup", "alice", "bob", 200)` is called again
- **THEN** `ValueError` is raised
- **AND** `"alice"` remains `800` and `"bob"` remains `400`

#### Scenario: Parameterized SQL safety against injection strings
- **GIVEN** an initialized SQLite ledger connection
- **WHEN** `create_account(conn, "a' OR '1'='1", 500)` and `get_account(conn, "a' OR '1'='1")` are called
- **THEN** the literal account identifier is stored and retrieved safely without SQL syntax errors or unintended table mutations
