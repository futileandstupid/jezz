# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview

The `ledger_store` package provides a Python 3.14 SQLite-backed double-entry-style cent ledger with strict Pydantic data contracts, exact integer arithmetic, parameterized SQL queries, and atomic balance transfers.

### Package Layout

- `src/ledger_store/contracts.py` — Pydantic v2 data models (`AccountRecord`, `TransferReceipt`).
- `src/ledger_store/repository.py` — SQLite schema initialization, account management, and atomic transfer operations.
- `tests/test_ledger_store.py` — `pytest` unit test suite covering normal flows, invariants, and all failure/edge cases.

---

## 2. Public API & Signatures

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

### US-1: Schema Initialization
As a **backend engineer**, I want to initialize the SQLite ledger schema idempotently on any `sqlite3.Connection`, so that accounts and transfer records are stored with database-level integrity constraints without failing on repeated startups.

### US-2: Account Creation & Lookup
As a **ledger service operator**, I want to create accounts with validated identifiers and non-negative integer cent balances and retrieve their current state, so that every account starts from a valid, auditable balance.

### US-3: Atomic Cent Transfers
As a **payment processor**, I want to execute atomic, idempotency-keyed (`tx_id`) integer cent transfers between two distinct accounts, so that funds are strictly conserved and failed transfers never leave partial balance mutations.

### US-4: Input Validation & SQL Injection Containment
As a **security engineer**, I want all database statements to use parameterized `?` placeholders and all invalid inputs or malformed fields to raise descriptive `ValueError` exceptions, so that the ledger is resilient against injection attacks and data corruption.

---

## 4. EARS Requirements

### Schema & Persistence
- **REQ-1**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the required `accounts` and `transfers` tables using `CREATE TABLE IF NOT EXISTS` with primary key constraints on `account_id` and `tx_id`, non-negative balance constraints (`balance_cents >= 0`), and positive transfer amount constraints (`amount_cents > 0`).
- **REQ-2**: WHEN `init_ledger_schema(conn)` is called multiple times on the same database connection, THE SYSTEM SHALL succeed idempotently without modifying or deleting existing account or transfer records.

### Data Contracts & Integer Arithmetic
- **REQ-3**: THE SYSTEM SHALL represent all monetary values exclusively as Python `int` cents and SQLite `INTEGER` values, never using `float` arithmetic.
- **REQ-4**: WHEN `AccountRecord` or `TransferReceipt` is instantiated with unexpected extra fields, THE SYSTEM SHALL reject the payload via Pydantic validation (`extra="forbid"`).

### Account Creation & Retrieval
- **REQ-5**: WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL persist the account using parameterized SQL (`?`) and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-6**: WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError` without mutating the database.
- **REQ-7**: WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` (or a non-integer/boolean value), THE SYSTEM SHALL raise a descriptive `ValueError` without mutating the database.
- **REQ-8**: WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists, THE SYSTEM SHALL raise a descriptive `ValueError` without altering the existing account balance.
- **REQ-9**: WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL query using parameterized SQL (`?`) and return `AccountRecord(account_id=account_id, balance_cents=...)`.
- **REQ-10**: WHEN `get_account(conn, account_id)` is called with an empty or unknown `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Atomic Transfers
- **REQ-11**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with a unique non-empty `tx_id`, two distinct existing accounts (`sender_id != recipient_id`), `amount_cents > 0`, and `sender.balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record the transfer with `tx_id` using parameterized SQL (`?`), and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-12**: WHEN `transfer_cents` completes successfully, THE SYSTEM SHALL strictly conserve total cents such that `new_sender_balance + new_recipient_balance == old_sender_balance + old_recipient_balance`.
- **REQ-13**: WHEN `transfer_cents` is called with an empty/whitespace-only `tx_id`, `sender_id`, or `recipient_id`, THE SYSTEM SHALL raise a descriptive `ValueError` without modifying any account or transfer rows.
- **REQ-14**: WHEN `transfer_cents` is called with `amount_cents <= 0` (or a non-integer/boolean value), THE SYSTEM SHALL raise a descriptive `ValueError` without modifying any account or transfer rows.
- **REQ-15**: WHEN `transfer_cents` is called with `sender_id == recipient_id` (self-transfer), THE SYSTEM SHALL raise a descriptive `ValueError` without modifying any account or transfer rows.
- **REQ-16**: WHEN `transfer_cents` is called where either `sender_id` or `recipient_id` does not exist, THE SYSTEM SHALL raise a descriptive `ValueError` without modifying any account or transfer rows.
- **REQ-17**: WHEN `transfer_cents` is called with a `tx_id` that has already been recorded, THE SYSTEM SHALL raise a descriptive `ValueError` without modifying any account balances.
- **REQ-18**: WHEN `transfer_cents` is called with `amount_cents > sender.balance_cents` (overdraft), THE SYSTEM SHALL raise a descriptive `ValueError` without modifying either account balance or inserting a transfer record.
- **REQ-19**: IF an error occurs mid-transfer, THE SYSTEM SHALL roll back the entire transaction/savepoint so that zero partial mutations are committed.
- **REQ-20**: THE SYSTEM SHALL execute all SQL statements using parameterized `?` placeholders and never interpolate user-supplied identifiers or values into SQL strings.

---

## 5. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- **GIVEN** a fresh in-memory SQLite connection `conn`
- **WHEN** `init_ledger_schema(conn)` is called twice in succession
- **THEN** both calls succeed without error and the ledger tables exist ready for operations

#### Scenario: Create and retrieve an account
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct_alice", 10_000)` is called followed by `get_account(conn, "acct_alice")`
- **THEN** both calls return `AccountRecord(account_id="acct_alice", balance_cents=10_000)`

#### Scenario: Create account with zero initial balance
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct_zero", 0)` is called
- **THEN** it succeeds and returns `AccountRecord(account_id="acct_zero", balance_cents=0)`

#### Scenario: Reject invalid account creation inputs
- **GIVEN** an initialized ledger database containing `acct_alice` with `5_000` cents
- **WHEN** `create_account` is called with `account_id=""`, `account_id="   "`, `initial_cents=-1`, or duplicate `account_id="acct_alice"`
- **THEN** each call raises `ValueError` and `acct_alice` retains its `5_000` cent balance

#### Scenario: Reject lookup of unknown account
- **GIVEN** an initialized ledger database
- **WHEN** `get_account(conn, "acct_missing")` is called
- **THEN** `ValueError` is raised

#### Scenario: Execute valid atomic transfer and conserve cents
- **GIVEN** `acct_alice` has `10_000` cents and `acct_bob` has `2_500` cents
- **WHEN** `transfer_cents(conn, "tx_001", "acct_alice", "acct_bob", 3_500)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx_001", sender_balance_cents=6_500, recipient_balance_cents=6_000, amount_cents=3_500)`
- **AND** `get_account(conn, "acct_alice").balance_cents == 6_500` and `get_account(conn, "acct_bob").balance_cents == 6_000`
- **AND** total cents remain strictly conserved (`12_500`)

#### Scenario: Reject non-positive transfer amounts
- **GIVEN** `acct_alice` has `10_000` cents and `acct_bob` has `2_500` cents
- **WHEN** `transfer_cents(conn, "tx_zero", "acct_alice", "acct_bob", 0)` or `transfer_cents(conn, "tx_neg", "acct_alice", "acct_bob", -100)` is called
- **THEN** `ValueError` is raised and both account balances remain unchanged

#### Scenario: Reject self-transfer
- **GIVEN** `acct_alice` has `10_000` cents
- **WHEN** `transfer_cents(conn, "tx_self", "acct_alice", "acct_alice", 100)` is called
- **THEN** `ValueError` is raised and `acct_alice` remains at `10_000` cents

#### Scenario: Reject transfer with unknown sender or recipient
- **GIVEN** `acct_alice` has `10_000` cents and `acct_ghost` does not exist
- **WHEN** `transfer_cents(conn, "tx_u1", "acct_ghost", "acct_alice", 100)` or `transfer_cents(conn, "tx_u2", "acct_alice", "acct_ghost", 100)` is called
- **THEN** `ValueError` is raised and `acct_alice` remains at `10_000` cents

#### Scenario: Reject duplicate transaction ID
- **GIVEN** `transfer_cents(conn, "tx_dup", "acct_alice", "acct_bob", 1_000)` has already succeeded
- **WHEN** `transfer_cents(conn, "tx_dup", "acct_alice", "acct_bob", 1_000)` is called a second time
- **THEN** `ValueError` is raised and no additional funds are moved

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** `acct_alice` has `500` cents and `acct_bob` has `1_000` cents
- **WHEN** `transfer_cents(conn, "tx_overdraft", "acct_alice", "acct_bob", 501)` is called
- **THEN** `ValueError` is raised
- **AND** `acct_alice` still has `500` cents, `acct_bob` still has `1_000` cents, and `tx_overdraft` is not recorded

#### Scenario: Parameterized SQL prevents injection
- **GIVEN** an initialized ledger database
- **WHEN** an account ID containing SQL metacharacters (e.g., `"alice'; DROP TABLE accounts; --"`) is passed to `create_account`, `get_account`, or `transfer_cents`
- **THEN** it is treated strictly as a literal string value without executing injected SQL or corrupting the schema
