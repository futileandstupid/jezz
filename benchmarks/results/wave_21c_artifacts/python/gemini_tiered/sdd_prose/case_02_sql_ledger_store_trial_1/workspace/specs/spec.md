# Specification: SQLite Ledger Store (`ledger_store`)

## 1. Overview

The `ledger_store` package provides a type-safe, atomic SQLite-backed financial ledger in Python 3.14. It manages accounts and exact integer-cent transfers using parameterized SQLite queries, Pydantic v2 data contracts, strict input validation, and transactional rollback guarantees so that partial mutations never occur and total cents across accounts are strictly conserved.

## 2. Package Layout & Public Contracts

### 2.1 Files

- `src/ledger_store/contracts.py` — Pydantic data models for account records and transfer receipts.
- `src/ledger_store/repository.py` — SQLite schema initialization, account lifecycle operations, and atomic cent-transfer operations.
- `tests/test_ledger_store.py` — `pytest` unit test suite verifying normal flows, validation errors, atomicity, and cent conservation.

### 2.2 Public Data Models (`src/ledger_store/contracts.py`)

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

- Both models MUST enforce strict field validation (rejecting unexpected extra fields via `ConfigDict(extra="forbid")` or equivalent strict configuration) and use exact `int` types for all monetary cent fields (never `float` or `bool`).

### 2.3 Public Repository Functions (`src/ledger_store/repository.py`)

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

### US-1: Ledger Initialization
As a backend service developer, I want to initialize the SQLite ledger schema idempotently on an open `sqlite3.Connection`, so that accounts and transfer tables with integrity constraints are ready before any ledger operations execute.

### US-2: Account Creation & Lookup
As a ledger operator, I want to create accounts with a non-negative integer cent balance and retrieve their current balances by `account_id`, so that every participant has a verified, exact-cent balance record.

### US-3: Atomic Cent Transfer
As a payment processor, I want to transfer a positive integer cent amount between two distinct existing accounts with a unique `tx_id`, so that sender and recipient balances update atomically with strict cent conservation and no overdrafts or duplicate postings.

### US-4: Fault Safety & Security Containment
As a security-conscious platform engineer, I want all SQL statements to use parameterized `?` placeholders and all invalid inputs or failed transfers to raise descriptive `ValueError` exceptions without leaving partial database mutations, so that the ledger remains consistent and protected against SQL injection.

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Schema Initialization
- **REQ-01**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the `accounts` table (with `account_id TEXT PRIMARY KEY` and `balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)`) and the `transfers` table (with `tx_id TEXT PRIMARY KEY`, `sender_id TEXT NOT NULL`, `recipient_id TEXT NOT NULL`, and `amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)`) using `CREATE TABLE IF NOT EXISTS`.
- **REQ-02**: WHEN `init_ledger_schema(conn)` is called multiple times on the same SQLite connection, THE SYSTEM SHALL succeed idempotently without dropping or modifying existing account or transfer rows.

### 4.2 Account Creation
- **REQ-03**: WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` (not empty or whitespace-only) and an integer `initial_cents >= 0` (excluding `bool` and `float`), THE SYSTEM SHALL insert the account into SQLite using parameterized `?` placeholders, commit the transaction, and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-04**: WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-05**: WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` or a non-integer monetary value, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-06**: WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists in the `accounts` table, THE SYSTEM SHALL raise `ValueError` without modifying the existing account balance.

### 4.3 Account Retrieval
- **REQ-07**: WHEN `get_account(conn, account_id)` is called with an existing `account_id`, THE SYSTEM SHALL query the `accounts` table using parameterized `?` placeholders and return an `AccountRecord` containing the exact stored `account_id` and `balance_cents`.
- **REQ-08**: WHEN `get_account(conn, account_id)` is called with an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError` with a descriptive message.

### 4.4 Atomic Transfers
- **REQ-09**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with a non-empty unique `tx_id`, distinct existing `sender_id` and `recipient_id`, an integer `amount_cents > 0`, and a sender balance greater than or equal to `amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record the transfer row for `tx_id`, commit the transaction, and return a `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-10**: WHEN `transfer_cents` is called with an empty or whitespace-only `tx_id`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-11**: WHEN `transfer_cents` is called with `amount_cents <= 0` or a non-integer monetary value, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-12**: WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-13**: WHEN `transfer_cents` is called with an unknown `sender_id` or an unknown `recipient_id`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-14**: WHEN `transfer_cents` is called with a `tx_id` that has already been recorded in `transfers`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-15**: WHEN `transfer_cents` is called with `amount_cents` exceeding the sender's current `balance_cents` (overdraft), THE SYSTEM SHALL raise `ValueError` and roll back any uncommitted changes so that neither account balance nor the `transfers` table is mutated.
- **REQ-16**: WHEN any database or validation error occurs mid-transfer inside `transfer_cents`, THE SYSTEM SHALL roll back the transaction atomically so no partial debit, partial credit, or orphan transfer record persists.

### 4.5 Security, Arithmetic, and Governance
- **REQ-17**: WHEN executing any SQL statement in `repository.py`, THE SYSTEM SHALL use parameterized `?` placeholders and never interpolate user-supplied values via string formatting or concatenation.
- **REQ-18**: WHEN performing balance calculations, THE SYSTEM SHALL use exact Python `int` arithmetic so total cents across all accounts are strictly conserved across every transfer.
- **REQ-19**: WHEN constructing `AccountRecord` or `TransferReceipt`, THE SYSTEM SHALL reject unexpected extra fields and validate field types via `pydantic.BaseModel`.

## 5. Acceptance Scenarios

#### Scenario: Idempotent schema initialization
- **GIVEN** a fresh in-memory `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called twice consecutively
- **THEN** both calls return `None` without error and both `accounts` and `transfers` tables exist

#### Scenario: Create and retrieve an account with zero or positive cents
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "acct-alice", 10000)` is called and then `get_account(conn, "acct-alice")` is called
- **THEN** both return `AccountRecord(account_id="acct-alice", balance_cents=10000)`
- **AND** `create_account(conn, "acct-zero", 0)` returns `AccountRecord(account_id="acct-zero", balance_cents=0)`

#### Scenario: Reject invalid account creation inputs
- **GIVEN** an initialized ledger database with existing account `"acct-alice"` having `5000` cents
- **WHEN** `create_account` is called with `account_id=""`, `account_id="   "`, `initial_cents=-1`, or duplicate `account_id="acct-alice"`
- **THEN** each call raises `ValueError`
- **AND** `get_account(conn, "acct-alice")` still returns `balance_cents=5000`

#### Scenario: Reject lookup of unknown account
- **GIVEN** an initialized ledger database without account `"acct-missing"`
- **WHEN** `get_account(conn, "acct-missing")` is called
- **THEN** `ValueError` is raised

#### Scenario: Successful atomic cent transfer with conservation
- **GIVEN** an initialized ledger with `"acct-alice"` at `10000` cents and `"acct-bob"` at `2500` cents
- **WHEN** `transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 3750)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=6250, recipient_balance_cents=6250, amount_cents=3750)`
- **AND** `get_account(conn, "acct-alice").balance_cents == 6250`
- **AND** `get_account(conn, "acct-bob").balance_cents == 6250`
- **AND** total cents across both accounts remains `12500`

#### Scenario: Transfer entire balance down to zero
- **GIVEN** an initialized ledger with `"acct-alice"` at `500` cents and `"acct-bob"` at `100` cents
- **WHEN** `transfer_cents(conn, "tx-all", "acct-alice", "acct-bob", 500)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-all", sender_balance_cents=0, recipient_balance_cents=600, amount_cents=500)`

#### Scenario: Reject non-positive transfer amount
- **GIVEN** an initialized ledger with `"acct-alice"` at `1000` cents and `"acct-bob"` at `1000` cents
- **WHEN** `transfer_cents(conn, "tx-zero", "acct-alice", "acct-bob", 0)` or `transfer_cents(conn, "tx-neg", "acct-alice", "acct-bob", -50)` is called
- **THEN** `ValueError` is raised
- **AND** both accounts remain at `1000` cents and neither `tx_id` is recorded

#### Scenario: Reject self-transfer
- **GIVEN** an initialized ledger with `"acct-alice"` at `1000` cents
- **WHEN** `transfer_cents(conn, "tx-self", "acct-alice", "acct-alice", 100)` is called
- **THEN** `ValueError` is raised
- **AND** `"acct-alice"` remains at `1000` cents and `"tx-self"` is not recorded

#### Scenario: Reject unknown sender or recipient without partial mutation
- **GIVEN** an initialized ledger with `"acct-alice"` at `1000` cents
- **WHEN** `transfer_cents(conn, "tx-bad-recip", "acct-alice", "acct-ghost", 100)` or `transfer_cents(conn, "tx-bad-sender", "acct-ghost", "acct-alice", 100)` is called
- **THEN** `ValueError` is raised
- **AND** `"acct-alice"` remains at `1000` cents and no transfer row is committed

#### Scenario: Reject duplicate tx_id without partial mutation
- **GIVEN** an initialized ledger where `"tx-001"` has already transferred `200` cents from `"acct-alice"` (`1000` -> `800`) to `"acct-bob"` (`500` -> `700`)
- **WHEN** `transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 200)` is called again
- **THEN** `ValueError` is raised
- **AND** `"acct-alice"` remains at `800` cents and `"acct-bob"` remains at `700` cents

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** an initialized ledger with `"acct-alice"` at `300` cents and `"acct-bob"` at `500` cents
- **WHEN** `transfer_cents(conn, "tx-overdraft", "acct-alice", "acct-bob", 301)` is called
- **THEN** `ValueError` is raised
- **AND** `"acct-alice"` remains at `300` cents, `"acct-bob"` remains at `500` cents, and `"tx-overdraft"` is not recorded

#### Scenario: Parameterized SQL resists injection payloads
- **GIVEN** an initialized ledger with `"acct-alice"` at `1000` cents
- **WHEN** `create_account(conn, "evil'; DROP TABLE accounts; --", 500)` and `get_account(conn, "evil'; DROP TABLE accounts; --")` are called
- **THEN** the literal `account_id` is stored and retrieved safely, and `"acct-alice"` remains intact at `1000` cents
