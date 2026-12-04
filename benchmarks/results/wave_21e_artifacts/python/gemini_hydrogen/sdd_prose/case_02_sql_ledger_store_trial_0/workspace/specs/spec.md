# Specification: SQLite Ledger Package (`ledger_store`)

## 1. Overview & Architecture

The `ledger_store` package provides a deterministic, atomic SQLite-backed financial ledger operating strictly in exact integer cents. It enforces strict input validation, parameterized SQL queries, and transactional atomicity to prevent partial state mutations.

### Target Layout
- `src/ledger_store/contracts.py` — Pydantic v2 data models.
- `src/ledger_store/repository.py` — SQLite schema initialization and ledger operations.
- `tests/test_ledger_store.py` — `pytest` unit test suite.

### Exact Public Signatures

#### `src/ledger_store/contracts.py`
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

#### `src/ledger_store/repository.py`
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

## 2. Persona User Stories

1. **Schema Provisioning**
   As a **Platform Engineer**, I want to initialize the SQLite ledger schema idempotently, so that accounts and transfer records are persisted safely with relational and uniqueness constraints.

2. **Account Creation & Lookup**
   As a **Ledger Service Operator**, I want to create accounts with an initial non-negative integer cent balance and retrieve existing account balances, so that account state is strictly validated and accurately reported.

3. **Atomic Cent Transfers**
   As a **Payment Processor**, I want to transfer an exact integer cent amount between two distinct accounts under a unique transaction ID, so that balances remain conserved and invalid or failed transfers never leave partial mutations.

---

## 3. EARS Requirements

### 3.1 Schema Initialization (`init_ledger_schema`)
- **REQ-1.1**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the `accounts` table (storing `account_id` as primary key and `balance_cents` as integer) and the `transfers` table (storing `tx_id` as primary key, `sender_id`, `recipient_id`, and `amount_cents`) if they do not already exist.
- **REQ-1.2**: WHEN `init_ledger_schema(conn)` is called multiple times on the same SQLite connection, THE SYSTEM SHALL execute idempotently without raising an error or altering existing data.

### 3.2 Account Management (`create_account`, `get_account`)
- **REQ-2.1**: WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0`, THE SYSTEM SHALL insert the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-2.2**: WHEN `create_account` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError` without modifying the database.
- **REQ-2.3**: WHEN `create_account` is called with `initial_cents < 0`, THE SYSTEM SHALL raise a descriptive `ValueError` without modifying the database.
- **REQ-2.4**: WHEN `create_account` is called with an `account_id` that already exists, THE SYSTEM SHALL raise a descriptive `ValueError` without overwriting the existing account.
- **REQ-2.5**: WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL query using parameterized SQL (`?`) and return an `AccountRecord` reflecting the current `balance_cents`.
- **REQ-2.6**: WHEN `get_account(conn, account_id)` is called for an unknown or empty `account_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 3.3 Atomic Transfers (`transfer_cents`)
- **REQ-3.1**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with valid, distinct accounts, a non-empty unique `tx_id`, `amount_cents > 0`, and `sender.balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id`, credit `recipient_id`, record `tx_id` in `transfers` using parameterized SQL (`?`), and return a `TransferReceipt` with the updated balances and `amount_cents`.
- **REQ-3.2**: WHEN `amount_cents <= 0`, THE SYSTEM SHALL raise a descriptive `ValueError` without mutating any account or transfer rows.
- **REQ-3.3**: WHEN `sender_id == recipient_id`, THE SYSTEM SHALL raise a descriptive `ValueError` rejecting the self-transfer without mutating any state.
- **REQ-3.4**: WHEN `tx_id` is empty or already exists in `transfers`, THE SYSTEM SHALL raise a descriptive `ValueError` without mutating any account balances.
- **REQ-3.5**: WHEN either `sender_id` or `recipient_id` does not exist, THE SYSTEM SHALL raise a descriptive `ValueError` without mutating any state.
- **REQ-3.6**: WHEN `sender` has `balance_cents < amount_cents` (overdraft), THE SYSTEM SHALL raise a descriptive `ValueError` and roll back any partial changes so neither balance nor `transfers` is modified.
- **REQ-3.7**: WHEN any error occurs mid-transaction during `transfer_cents`, THE SYSTEM SHALL roll back the transaction so total system cents remain strictly conserved.

---

## 4. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- **GIVEN** an open `sqlite3.Connection` to an in-memory or file-backed database
- **WHEN** `init_ledger_schema(conn)` is called twice in succession
- **THEN** both calls succeed, `accounts` and `transfers` tables exist, and no data is lost

#### Scenario: Create and retrieve an account
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "alice", 5000)` is called followed by `get_account(conn, "alice")`
- **THEN** both return `AccountRecord(account_id="alice", balance_cents=5000)`

#### Scenario: Reject invalid account creation
- **GIVEN** an initialized ledger database with account `"alice"` (balance `1000`)
- **WHEN** `create_account` is called with `""`, `initial_cents=-1`, or duplicate `"alice"`
- **THEN** each call raises `ValueError` and `"alice"` retains `balance_cents=1000`

#### Scenario: Reject unknown account lookup
- **GIVEN** an initialized ledger database without account `"missing"`
- **WHEN** `get_account(conn, "missing")` is called
- **THEN** `ValueError` is raised

#### Scenario: Successful atomic transfer conserves total cents
- **GIVEN** `"alice"` with `1000` cents and `"bob"` with `250` cents
- **WHEN** `transfer_cents(conn, "tx-1", "alice", "bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-1", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)` and the sum of balances remains `1250`

#### Scenario: Reject non-positive transfer amount
- **GIVEN** `"alice"` with `1000` cents and `"bob"` with `250` cents
- **WHEN** `transfer_cents(conn, "tx-zero", "alice", "bob", 0)` or `-50` is called
- **THEN** `ValueError` is raised and both balances remain unchanged

#### Scenario: Reject self-transfer
- **GIVEN** `"alice"` with `1000` cents
- **WHEN** `transfer_cents(conn, "tx-self", "alice", "alice", 100)` is called
- **THEN** `ValueError` is raised and `"alice"` retains `1000` cents

#### Scenario: Reject duplicate transaction ID
- **GIVEN** a completed transfer with `tx_id="tx-1"` between `"alice"` and `"bob"`
- **WHEN** `transfer_cents(conn, "tx-1", "alice", "bob", 100)` is called again
- **THEN** `ValueError` is raised and no balances change

#### Scenario: Reject unknown sender or recipient without partial mutation
- **GIVEN** `"alice"` with `1000` cents and no `"ghost"` account
- **WHEN** `transfer_cents(conn, "tx-u1", "alice", "ghost", 100)` or `transfer_cents(conn, "tx-u2", "ghost", "alice", 100)` is called
- **THEN** `ValueError` is raised and `"alice"` retains `1000` cents

#### Scenario: Reject overdraft without partial mutation
- **GIVEN** `"alice"` with `300` cents and `"bob"` with `250` cents
- **WHEN** `transfer_cents(conn, "tx-od", "alice", "bob", 500)` is called
- **THEN** `ValueError` is raised, `"alice"` retains `300` cents, `"bob"` retains `250` cents, and `"tx-od"` is not recorded
