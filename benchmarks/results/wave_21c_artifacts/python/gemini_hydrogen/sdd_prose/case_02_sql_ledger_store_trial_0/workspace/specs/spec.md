# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview & Package Layout

Implement the `ledger_store` Python 3.14 package backed by SQLite using exact integer cent arithmetic, `pydantic.BaseModel` data contracts, and parameterized SQL queries (`?`).

Required files:
- `src/ledger_store/contracts.py`
- `src/ledger_store/repository.py`
- `tests/test_ledger_store.py`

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

### `src/ledger_store/repository.py`

```python
import sqlite3
from ledger_store.contracts import AccountRecord, TransferReceipt

def init_ledger_schema(conn: sqlite3.Connection) -> None: ...
def create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord: ...
def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord: ...
def transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt: ...
```

---

## 3. Persona User Stories

- **US-1 (Ledger Administrator):** As a ledger administrator, I want to initialize the SQLite ledger schema idempotently, so that accounts and transfer records can be safely persisted without losing existing data.
- **US-2 (Account Onboarding Service):** As an account onboarding service, I want to create accounts with a non-empty identifier and a non-negative integer cent balance, so that invalid or duplicate accounts are rejected before entering the ledger.
- **US-3 (Account Query Consumer):** As a balance query consumer, I want to retrieve an account's current integer cent balance by its identifier and receive a clear `ValueError` for unknown accounts, so that callers never receive fabricated or stale balances.
- **US-4 (Payment Settlement Engine):** As a payment settlement engine, I want to execute atomic, idempotency-checked cent transfers between two distinct accounts, so that overdrafts, duplicate transaction IDs, invalid amounts, and partial mutations are prevented.

---

## 4. EARS Requirements

### Schema Initialization
- **REQ-01:** WHEN `init_ledger_schema(conn)` is called on a `sqlite3.Connection`, THE SYSTEM SHALL create the required accounts and transfers tables (if they do not already exist) using parameterized/DDL-safe SQL statements.
- **REQ-02:** WHEN `init_ledger_schema(conn)` is called multiple times on the same database, THE SYSTEM SHALL succeed idempotently without modifying or deleting existing account or transfer rows.

### Account Creation & Retrieval
- **REQ-03:** WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL persist the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-04:** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without inserting a row.
- **REQ-05:** WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0`, THE SYSTEM SHALL raise `ValueError` without inserting a row.
- **REQ-06:** WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists in the ledger, THE SYSTEM SHALL raise `ValueError` without overwriting the existing account.
- **REQ-07:** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return `AccountRecord` with the exact stored `account_id` and `balance_cents`.
- **REQ-08:** WHEN `get_account(conn, account_id)` is called for an empty or unknown `account_id`, THE SYSTEM SHALL raise `ValueError`.

### Atomic Cent Transfers
- **REQ-09:** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid distinct accounts, a unique non-empty `tx_id`, `amount_cents > 0`, and `sender_balance >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-10:** WHEN `transfer_cents` is called with `amount_cents <= 0` or an empty `tx_id`, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer table.
- **REQ-11:** WHEN `transfer_cents` is called with `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` (rejecting self-transfers) without mutating any account or transfer table.
- **REQ-12:** WHEN `transfer_cents` is called and either `sender_id` or `recipient_id` does not exist, THE SYSTEM SHALL raise `ValueError` without mutating any account or transfer table.
- **REQ-13:** WHEN `transfer_cents` is called with a `tx_id` that has already been recorded, THE SYSTEM SHALL raise `ValueError` without mutating any account balance.
- **REQ-14:** WHEN `transfer_cents` is called with `amount_cents` exceeding the sender's current `balance_cents`, THE SYSTEM SHALL raise `ValueError` (rejecting overdrafts) and roll back any partial mutation so both accounts retain their prior balances and `tx_id` is not recorded.
- **REQ-15:** THE SYSTEM SHALL perform all monetary calculations exclusively with Python `int` and SQLite `INTEGER` values (never `float`), strictly conserving total cents across all accounts.

---

## 5. Acceptance Scenarios

#### Scenario: Initialize ledger schema idempotently
GIVEN an open SQLite connection
WHEN `init_ledger_schema(conn)` is called twice in succession
THEN both calls succeed without error and the ledger tables are ready for account and transfer operations.

#### Scenario: Create and retrieve an account
GIVEN an initialized ledger database
WHEN `create_account(conn, "alice", 1000)` is called followed by `get_account(conn, "alice")`
THEN both calls return `AccountRecord(account_id="alice", balance_cents=1000)`.

#### Scenario: Reject invalid account creation
GIVEN an initialized ledger database containing account `"alice"` with balance `1000`
WHEN `create_account` is called with `""`, negative `initial_cents` (e.g., `-1`), or duplicate `"alice"`
THEN each call raises `ValueError` and `get_account(conn, "alice")` still returns `balance_cents=1000`.

#### Scenario: Reject unknown account lookup
GIVEN an initialized ledger database without account `"unknown"`
WHEN `get_account(conn, "unknown")` is called
THEN `ValueError` is raised.

#### Scenario: Execute valid atomic transfer
GIVEN accounts `"alice"` (`1000` cents) and `"bob"` (`250` cents)
WHEN `transfer_cents(conn, "tx-1", "alice", "bob", 400)` is called
THEN it returns `TransferReceipt(tx_id="tx-1", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)` and subsequent `get_account` calls reflect `600` and `650` cents respectively.

#### Scenario: Reject invalid transfer inputs without partial mutations
GIVEN accounts `"alice"` (`500` cents) and `"bob"` (`200` cents) and a completed transfer `"tx-dup"`
WHEN `transfer_cents` is called with `amount_cents <= 0`, `sender_id == recipient_id`, an unknown sender or recipient, a duplicate `tx_id` (`"tx-dup"`), or `amount_cents > 500` (overdraft)
THEN every invalid call raises `ValueError` and both `"alice"` and `"bob"` retain their exact pre-call balances with total cents conserved.
