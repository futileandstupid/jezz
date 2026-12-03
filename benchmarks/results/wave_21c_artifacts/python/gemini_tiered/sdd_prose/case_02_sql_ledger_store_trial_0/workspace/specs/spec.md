# Specification: SQLite Ledger Store (`ledger_store`)

## 1. Overview

The `ledger_store` package provides a type-safe, SQLite-backed double-entry-style monetary ledger operating strictly on exact integer cents. It enforces parameterized SQL queries, atomic balance transfers with transaction deduplication, strict input validation via descriptive `ValueError` exceptions, and conservation of funds across all operations. The implementation targets Python 3.14 and uses `pydantic.BaseModel` for structured data contracts.

## 2. Package Layout & Public API Signatures

### Package Structure
- `src/ledger_store/__init__.py`
- `src/ledger_store/contracts.py`
- `src/ledger_store/repository.py`
- `tests/test_ledger_store.py`

### Data Contracts (`src/ledger_store/contracts.py`)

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

- Both models SHALL reject unexpected extra fields (e.g., via `model_config = ConfigDict(extra="forbid")`) and strictly validate field types (no `float` coercion for integer cent amounts).

### Repository Functions (`src/ledger_store/repository.py`)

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

## 3. Persona User Stories

### US-1: Ledger Schema Initialization
**As a** backend service operator,
**I want** to initialize the SQLite ledger schema on a provided database connection,
**so that** the required account and transfer tables and constraints exist safely and idempotently before processing financial operations.

### US-2: Account Creation & Lookup
**As a** financial application developer,
**I want** to create accounts with a non-negative integer cent balance and retrieve account balances by `account_id`,
**so that** every participant has a unique, accurately tracked ledger account and invalid or missing accounts fail fast.

### US-3: Atomic Cent Transfers
**As a** payments engineer,
**I want** to transfer a positive integer cent amount from a sender account to a distinct recipient account under a unique `tx_id`,
**so that** funds are conserved atomically, duplicate transactions and overdrafts are rejected, and failed transfers leave zero partial mutations.

### US-4: Security & Input Integrity
**As a** security engineer,
**I want** all SQL operations to use parameterized `?` placeholders and all monetary calculations to use exact integer arithmetic,
**so that** the ledger is immune to SQL injection and floating-point rounding errors.

## 4. Functional Requirements (EARS)

### Schema Management
- **REQ-01**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the required SQLite tables for accounts (with `account_id` as primary key and non-negative integer `balance_cents`) and transfers (with `tx_id` as primary key, `sender_id`, `recipient_id`, and positive integer `amount_cents`) using `CREATE TABLE IF NOT EXISTS`.
- **REQ-02**: WHEN `init_ledger_schema(conn)` is called multiple times on the same SQLite connection, THE SYSTEM SHALL succeed idempotently without destroying existing account or transfer records.

### Account Creation
- **REQ-03**: WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and an exact integer `initial_cents >= 0`, THE SYSTEM SHALL persist the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-04**: WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` and leave the database unmodified.
- **REQ-05**: WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` or a non-integer value (including `bool` or `float`), THE SYSTEM SHALL raise `ValueError` and leave the database unmodified.
- **REQ-06**: WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists in the ledger, THE SYSTEM SHALL raise `ValueError` and preserve the existing account's balance.

### Account Retrieval
- **REQ-07**: WHEN `get_account(conn, account_id)` is called for an existing `account_id`, THE SYSTEM SHALL query the database using parameterized SQL (`?`) and return an `AccountRecord` reflecting the current integer `balance_cents`.
- **REQ-08**: WHEN `get_account(conn, account_id)` is called with an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.

### Atomic Transfers
- **REQ-09**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid, non-empty identifiers, distinct existing `sender_id` and `recipient_id`, an unused `tx_id`, and an exact integer `amount_cents > 0` not exceeding the sender's balance, THE SYSTEM SHALL execute an atomic database transaction that deducts `amount_cents` from the sender, credits `amount_cents` to the recipient, records the transfer under `tx_id`, and returns a `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-10**: WHEN `transfer_cents` is called with `amount_cents <= 0` or a non-integer value (including `bool` or `float`), THE SYSTEM SHALL raise `ValueError` without mutating any balances or transfer records.
- **REQ-11**: WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any balances or transfer records.
- **REQ-12**: WHEN `transfer_cents` is called with an empty or whitespace-only `tx_id`, `sender_id`, or `recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any balances or transfer records.
- **REQ-13**: WHEN `transfer_cents` is called where either `sender_id` or `recipient_id` does not exist in the ledger, THE SYSTEM SHALL raise `ValueError` without mutating any balances or transfer records.
- **REQ-14**: WHEN `transfer_cents` is called with a `tx_id` that has already been committed, THE SYSTEM SHALL raise `ValueError` without mutating any balances or transfer records.
- **REQ-15**: WHEN `transfer_cents` is called with `amount_cents` greater than the sender's current `balance_cents` (overdraft), THE SYSTEM SHALL raise `ValueError` without mutating any balances or transfer records.
- **REQ-16**: IF an unexpected database error occurs mid-transfer, THEN THE SYSTEM SHALL roll back the transaction so that neither account balance nor the transfer log contains partial mutations, and propagate the error rather than swallowing it.

### Non-Functional & Governance Requirements
- **REQ-17**: THE SYSTEM SHALL use parameterized SQL placeholders (`?`) for every query and DML statement with dynamic values; string interpolation or concatenation of user inputs into SQL is strictly prohibited.
- **REQ-18**: THE SYSTEM SHALL perform all balance arithmetic using exact Python `int` and SQLite `INTEGER` types, strictly conserving the sum of account balances across every transfer (`sender_before + recipient_before == sender_after + recipient_after`).
- **REQ-19**: THE SYSTEM SHALL provide explicit Python 3.14 type annotations on all public and helper functions and methods.

## 5. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- **GIVEN** a fresh SQLite connection `conn`
- **WHEN** `init_ledger_schema(conn)` is called twice in succession
- **THEN** both calls succeed and return `None`
- **AND** existing accounts created between the first and second calls remain intact.

#### Scenario: Create and retrieve an account with zero or positive balance
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct_alice", 1000)` and `create_account(conn, "acct_zero", 0)` are called
- **THEN** `create_account` returns `AccountRecord(account_id="acct_alice", balance_cents=1000)` and `AccountRecord(account_id="acct_zero", balance_cents=0)` respectively
- **AND** `get_account(conn, "acct_alice")` returns `AccountRecord(account_id="acct_alice", balance_cents=1000)`.

#### Scenario: Reject invalid account creation inputs
- **GIVEN** an initialized ledger database containing `acct_alice` with balance `1000`
- **WHEN** `create_account` is called with `account_id=""`, `account_id="   "`, `initial_cents=-1`, or duplicate `account_id="acct_alice"`
- **THEN** each call raises `ValueError`
- **AND** `get_account(conn, "acct_alice")` still returns `balance_cents=1000`.

#### Scenario: Reject lookup of an unknown account
- **GIVEN** an initialized ledger database
- **WHEN** `get_account(conn, "acct_missing")` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Execute a valid atomic cent transfer
- **GIVEN** an initialized ledger database with `acct_alice` having `1000` cents and `acct_bob` having `250` cents
- **WHEN** `transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx_001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- **AND** `get_account(conn, "acct_alice").balance_cents == 600`
- **AND** `get_account(conn, "acct_bob").balance_cents == 650`
- **AND** total cents across both accounts remain conserved at `1250`.

#### Scenario: Transfer entire remaining balance
- **GIVEN** an initialized ledger database with `acct_alice` having `500` cents and `acct_bob` having `0` cents
- **WHEN** `transfer_cents(conn, "tx_drain", "acct_alice", "acct_bob", 500)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx_drain", sender_balance_cents=0, recipient_balance_cents=500, amount_cents=500)`.

#### Scenario: Reject non-positive transfer amount
- **GIVEN** an initialized ledger database with `acct_alice` (`1000` cents) and `acct_bob` (`250` cents)
- **WHEN** `transfer_cents` is called with `amount_cents=0` or `amount_cents=-50`
- **THEN** `ValueError` is raised
- **AND** balances remain `1000` and `250` with no transfer recorded.

#### Scenario: Reject self-transfer
- **GIVEN** an initialized ledger database with `acct_alice` (`1000` cents)
- **WHEN** `transfer_cents(conn, "tx_self", "acct_alice", "acct_alice", 100)` is called
- **THEN** `ValueError` is raised
- **AND** `acct_alice` still has `1000` cents and `tx_self` is not recorded.

#### Scenario: Reject transfer involving an unknown account
- **GIVEN** an initialized ledger database with only `acct_alice` (`1000` cents)
- **WHEN** `transfer_cents(conn, "tx_u1", "acct_alice", "acct_unknown", 100)` or `transfer_cents(conn, "tx_u2", "acct_unknown", "acct_alice", 100)` is called
- **THEN** `ValueError` is raised in both cases
- **AND** `acct_alice` still has `1000` cents and neither transaction is recorded.

#### Scenario: Reject duplicate transaction ID
- **GIVEN** an initialized ledger database where `transfer_cents(conn, "tx_dup", "acct_alice", "acct_bob", 100)` has already succeeded (leaving `acct_alice` at `900` and `acct_bob` at `350`)
- **WHEN** `transfer_cents(conn, "tx_dup", "acct_alice", "acct_bob", 100)` is called a second time
- **THEN** `ValueError` is raised
- **AND** `acct_alice` remains at `900` cents and `acct_bob` remains at `350` cents.

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** an initialized ledger database with `acct_alice` (`100` cents) and `acct_bob` (`250` cents)
- **WHEN** `transfer_cents(conn, "tx_overdraft", "acct_alice", "acct_bob", 101)` is called
- **THEN** `ValueError` is raised
- **AND** `acct_alice` still has `100` cents, `acct_bob` still has `250` cents, and `tx_overdraft` is not recorded.

#### Scenario: Parameterized SQL resists injection payloads
- **GIVEN** an initialized ledger database with `acct_alice` (`1000` cents)
- **WHEN** `create_account(conn, "bob'; DROP TABLE accounts; --", 500)` and `get_account(conn, "bob'; DROP TABLE accounts; --")` are called
- **THEN** the literal identifier is stored and retrieved safely as an `AccountRecord`
- **AND** `acct_alice` remains unaffected.
