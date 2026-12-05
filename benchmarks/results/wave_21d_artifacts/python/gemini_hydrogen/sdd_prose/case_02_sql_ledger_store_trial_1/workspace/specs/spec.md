# Specification: `ledger_store` SQLite Ledger Package

## Overview

The `ledger_store` package provides a type-safe, transactional SQLite-backed financial ledger using exact integer cent arithmetic (`int`). It enforces strict input validation, parameterized SQL queries, and atomic balance transfers with zero partial mutations.

### Package & File Layout

- `src/ledger_store/contracts.py` — Pydantic data contracts (`AccountRecord`, `TransferReceipt`)
- `src/ledger_store/repository.py` — SQLite schema initialization, account management, and atomic transfer operations
- `tests/test_ledger_store.py` — `pytest` unit test suite covering normal flows and edge cases

---

## Public Signatures & Data Contracts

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

## Persona User Stories

1. **Schema Initialization (Platform Engineer)**
   As a platform engineer, I want to initialize the ledger database schema idempotently on a SQLite connection, so that account and transaction tables exist with integrity constraints before any ledger operations run.

2. **Account Creation (Account Administrator)**
   As an account administrator, I want to create ledger accounts with an explicit non-negative integer cent balance, so that accounts start with an exact, auditable balance and invalid or duplicate accounts are rejected.

3. **Account Lookup (Ledger Consumer)**
   As a ledger consumer, I want to retrieve an account's current state by its identifier, so that I can inspect exact cent balances and receive a clear error if the account does not exist.

4. **Atomic Cent Transfer (Payment Processor)**
   As a payment processor, I want to transfer an exact positive integer cent amount between two distinct accounts under a unique transaction ID, so that funds are conserved atomically and invalid, duplicate, or overdraft transfers leave all balances unchanged.

---

## EARS Requirements

### REQ-1: Schema Initialization
- **REQ-1.1:** WHEN `init_ledger_schema(conn)` is called on a valid `sqlite3.Connection`, THE SYSTEM SHALL create the `accounts` and `transfers` (or ledger transaction) tables if they do not already exist, enforcing unique `account_id` and unique `tx_id` constraints.
- **REQ-1.2:** WHEN `init_ledger_schema(conn)` is called multiple times on the same database, THE SYSTEM SHALL succeed idempotently without destroying existing account or transfer data.

### REQ-2: Account Creation
- **REQ-2.1:** WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL insert the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-2.2:** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-2.3:** WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-2.4:** WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists in the ledger, THE SYSTEM SHALL raise `ValueError` without modifying the existing account.

### REQ-3: Account Retrieval
- **REQ-3.1:** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL query the database using parameterized SQL (`?`) and return `AccountRecord` with the account's exact `account_id` and integer `balance_cents`.
- **REQ-3.2:** WHEN `get_account(conn, account_id)` is called with an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.

### REQ-4: Atomic Transfers & Conservation
- **REQ-4.1:** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid distinct accounts, a unique non-empty `tx_id`, `amount_cents > 0`, and `sender_balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-4.2:** WHEN `transfer_cents` is called with `amount_cents <= 0`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer record.
- **REQ-4.3:** WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer record.
- **REQ-4.4:** WHEN `transfer_cents` is called with an empty `tx_id` or a `tx_id` that has already been recorded, THE SYSTEM SHALL raise `ValueError` without mutating any account balances.
- **REQ-4.5:** WHEN `transfer_cents` is called where either `sender_id` or `recipient_id` does not exist, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer record.
- **REQ-4.6:** WHEN `transfer_cents` is called with `amount_cents` exceeding the sender's current `balance_cents`, THE SYSTEM SHALL raise `ValueError` and roll back any partial changes so both accounts retain their prior balances.
- **REQ-4.7:** WHEN any SQL or validation error occurs mid-transfer, THE SYSTEM SHALL roll back the transaction so total cents across all accounts remain strictly conserved.

### REQ-5: Integer Arithmetic & SQL Safety
- **REQ-5.1:** THE SYSTEM SHALL represent all monetary values exclusively as `int` cents and SHALL NOT use `float` arithmetic.
- **REQ-5.2:** THE SYSTEM SHALL use parameterized SQL placeholders (`?`) for all queries and statements.

---

## Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- **GIVEN** an open in-memory or file-backed `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called twice in succession
- **THEN** both calls return `None` without raising an error, and existing records remain intact.

#### Scenario: Create valid account with zero or positive balance
- **GIVEN** an initialized ledger schema
- **WHEN** `create_account(conn, "acct-alice", 1000)` is called
- **THEN** it returns `AccountRecord(account_id="acct-alice", balance_cents=1000)` and `get_account(conn, "acct-alice")` returns the same record.

#### Scenario: Reject invalid account creation inputs
- **GIVEN** an initialized ledger schema with existing account `"acct-alice"`
- **WHEN** `create_account` is called with `""` (empty `account_id`), `initial_cents=-1`, or duplicate `"acct-alice"`
- **THEN** each call raises `ValueError` and the existing account balance remains unchanged.

#### Scenario: Retrieve unknown account raises ValueError
- **GIVEN** an initialized ledger schema
- **WHEN** `get_account(conn, "acct-missing")` is called
- **THEN** `ValueError` is raised.

#### Scenario: Successful atomic transfer conserves total cents
- **GIVEN** `"acct-alice"` with `balance_cents=1000` and `"acct-bob"` with `balance_cents=250`
- **WHEN** `transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)`
- **AND** `get_account(conn, "acct-alice").balance_cents == 600` and `get_account(conn, "acct-bob").balance_cents == 650`.

#### Scenario: Reject non-positive transfer amount
- **GIVEN** `"acct-alice"` with `balance_cents=1000` and `"acct-bob"` with `balance_cents=250`
- **WHEN** `transfer_cents(conn, "tx-002", "acct-alice", "acct-bob", 0)` or `amount_cents=-50` is called
- **THEN** `ValueError` is raised and both account balances remain `1000` and `250`.

#### Scenario: Reject self-transfer
- **GIVEN** `"acct-alice"` with `balance_cents=1000`
- **WHEN** `transfer_cents(conn, "tx-003", "acct-alice", "acct-alice", 100)` is called
- **THEN** `ValueError` is raised and `"acct-alice"` retains `balance_cents=1000`.

#### Scenario: Reject transfer with unknown sender or recipient
- **GIVEN** `"acct-alice"` with `balance_cents=1000` and no `"acct-ghost"`
- **WHEN** `transfer_cents(conn, "tx-004", "acct-alice", "acct-ghost", 100)` or `transfer_cents(conn, "tx-005", "acct-ghost", "acct-alice", 100)` is called
- **THEN** `ValueError` is raised and `"acct-alice"` retains `balance_cents=1000`.

#### Scenario: Reject duplicate tx_id without double-spend
- **GIVEN** a completed transfer with `tx_id="tx-001"` between `"acct-alice"` (now `600`) and `"acct-bob"` (now `650`)
- **WHEN** `transfer_cents(conn, "tx-001", "acct-alice", "acct-bob", 100)` is called again
- **THEN** `ValueError` is raised and balances remain `600` and `650`.

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** `"acct-alice"` with `balance_cents=600` and `"acct-bob"` with `balance_cents=650`
- **WHEN** `transfer_cents(conn, "tx-006", "acct-alice", "acct-bob", 601)` is called
- **THEN** `ValueError` is raised and balances remain `600` and `650`.
