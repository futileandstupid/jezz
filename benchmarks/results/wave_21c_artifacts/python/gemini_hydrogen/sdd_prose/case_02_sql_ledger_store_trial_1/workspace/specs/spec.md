# Specification: SQLite Ledger Store (`ledger_store`)

## 1. Overview

The `ledger_store` package provides a deterministic, SQLite-backed monetary ledger operating exclusively in exact integer cents. It exposes typed Pydantic v2 contracts and atomic, parameterized repository operations for schema initialization, account creation, account lookup, and fund transfers without partial mutations.

---

## 2. Target Package Layout & Public Signatures

- Package: `ledger_store`
- Module Paths:
  - `src/ledger_store/contracts.py`
  - `src/ledger_store/repository.py`
  - `tests/test_ledger_store.py`

### 2.1 `src/ledger_store/contracts.py`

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

### 2.2 `src/ledger_store/repository.py`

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

1. **Schema Provisioning**
   - **As a** platform engineer,
   - **I want** a single idempotent function `init_ledger_schema(conn)` to create the required SQLite tables and constraints,
   - **so that** the ledger database can be initialized safely on startup or in isolated test fixtures.

2. **Account Creation**
   - **As a** ledger service developer,
   - **I want** to create accounts with a unique non-empty `account_id` and non-negative integer `initial_cents`,
   - **so that** invalid or duplicate accounts are rejected immediately with a `ValueError`.

3. **Account Retrieval**
   - **As a** ledger service developer,
   - **I want** to query an account's current state by `account_id` and receive an `AccountRecord`,
   - **so that** callers can inspect exact integer balances and receive a `ValueError` when an account does not exist.

4. **Atomic Cent Transfers**
   - **As a** financial application operator,
   - **I want** `transfer_cents` to move exact integer cents atomically between two distinct accounts with idempotent `tx_id` enforcement,
   - **so that** overdrafts, duplicate transactions, self-transfers, invalid amounts, or unknown accounts never leave partial balance mutations.

---

## 4. EARS Requirements

### 4.1 Schema Initialization (`init_ledger_schema`)
- **REQ-01**: WHEN `init_ledger_schema(conn)` is called on a `sqlite3.Connection`, THE SYSTEM SHALL create the `accounts` and `ledger_transactions` (or equivalent) tables using `CREATE TABLE IF NOT EXISTS` so that repeated invocations are idempotent.
- **REQ-02**: WHEN the schema is initialized, THE SYSTEM SHALL enforce primary key uniqueness on `accounts.account_id` and `tx_id`, and store all monetary balances and transfer amounts as SQLite `INTEGER` values.

### 4.2 Account Creation (`create_account`)
- **REQ-03**: WHEN `create_account(conn, account_id, initial_cents)` is called with a valid non-empty `account_id` (not empty or whitespace-only) and `initial_cents >= 0`, THE SYSTEM SHALL insert the account using parameterized SQL (`?` placeholders) and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-04**: WHEN `create_account` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-05**: WHEN `create_account` is called with `initial_cents < 0`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-06**: WHEN `create_account` is called with an `account_id` that already exists in the `accounts` table, THE SYSTEM SHALL raise `ValueError` without modifying the existing account.

### 4.3 Account Lookup (`get_account`)
- **REQ-07**: WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL query using parameterized SQL (`?`) and return `AccountRecord(account_id=..., balance_cents=...)`.
- **REQ-08**: WHEN `get_account(conn, account_id)` is called for an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.

### 4.4 Atomic Transfers (`transfer_cents`)
- **REQ-09**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid distinct accounts, a unique non-empty `tx_id`, `amount_cents > 0`, and `sender_balance >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-10**: WHEN `transfer_cents` is called with `amount_cents <= 0`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transaction rows.
- **REQ-11**: WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transaction rows.
- **REQ-12**: WHEN `transfer_cents` is called with an empty `tx_id`, or an unknown `sender_id` or `recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transaction rows.
- **REQ-13**: WHEN `transfer_cents` is called with a `tx_id` that has already been committed, THE SYSTEM SHALL raise `ValueError` without mutating any account balances or inserting a duplicate transaction.
- **REQ-14**: WHEN `transfer_cents` is called where the sender's `balance_cents < amount_cents` (overdraft), THE SYSTEM SHALL raise `ValueError` and roll back or avoid any partial mutation so both sender and recipient balances remain unchanged.
- **REQ-15**: THE SYSTEM SHALL execute all SQL statements in `repository.py` using parameterized placeholders (`?`) and exact integer arithmetic (`int`), never using `float` or string interpolation for SQL values.

---

## 5. Acceptance Scenarios

#### Scenario: Initialize ledger schema idempotently
- **GIVEN** an open in-memory `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called twice consecutively
- **THEN** both calls succeed without error and the ledger tables exist.

#### Scenario: Create and retrieve an account
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "alice", 5000)` is called followed by `get_account(conn, "alice")`
- **THEN** both return `AccountRecord(account_id="alice", balance_cents=5000)`.

#### Scenario: Reject invalid account creation inputs
- **GIVEN** an initialized ledger database with existing account `"alice"` (balance `5000`)
- **WHEN** `create_account` is called with `""` (empty ID), `"   "` (whitespace ID), `initial_cents=-1`, or duplicate `"alice"`
- **THEN** each call raises `ValueError` and `"alice"` retains `balance_cents=5000`.

#### Scenario: Raise ValueError when getting an unknown account
- **GIVEN** an initialized ledger database
- **WHEN** `get_account(conn, "nonexistent")` is called
- **THEN** `ValueError` is raised.

#### Scenario: Execute a valid atomic cent transfer
- **GIVEN** accounts `"alice"` (`1000` cents) and `"bob"` (`250` cents)
- **WHEN** `transfer_cents(conn, "tx-001", "alice", "bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)` and `get_account` confirms `"alice"` has `600` and `"bob"` has `650`.

#### Scenario: Reject non-positive transfer amount without mutation
- **GIVEN** accounts `"alice"` (`1000` cents) and `"bob"` (`250` cents)
- **WHEN** `transfer_cents(conn, "tx-002", "alice", "bob", 0)` or `amount_cents=-50` is called
- **THEN** `ValueError` is raised and both account balances remain `1000` and `250`.

#### Scenario: Reject self-transfer without mutation
- **GIVEN** account `"alice"` (`1000` cents)
- **WHEN** `transfer_cents(conn, "tx-003", "alice", "alice", 100)` is called
- **THEN** `ValueError` is raised and `"alice"` still has `1000` cents.

#### Scenario: Reject transfer involving unknown account without mutation
- **GIVEN** account `"alice"` (`1000` cents) and no `"charlie"` account
- **WHEN** `transfer_cents(conn, "tx-004", "alice", "charlie", 100)` or `transfer_cents(conn, "tx-005", "charlie", "alice", 100)` is called
- **THEN** `ValueError` is raised and `"alice"` still has `1000` cents.

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** accounts `"alice"` (`300` cents) and `"bob"` (`250` cents)
- **WHEN** `transfer_cents(conn, "tx-006", "alice", "bob", 301)` is called
- **THEN** `ValueError` is raised, `"alice"` retains `300` cents, `"bob"` retains `250` cents, and `"tx-006"` is not recorded.

#### Scenario: Reject duplicate transaction ID without double-spending
- **GIVEN** `transfer_cents(conn, "tx-007", "alice", "bob", 100)` has already succeeded
- **WHEN** `transfer_cents(conn, "tx-007", "alice", "bob", 100)` is called again
- **THEN** `ValueError` is raised and account balances are unchanged from after the first transfer.
