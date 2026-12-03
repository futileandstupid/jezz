# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview & Scope

The `ledger_store` package provides a type-safe, atomic SQLite-backed financial ledger in Python 3.14. All monetary values are represented strictly as integer cents (`int`) to guarantee exact conservation of funds with zero floating-point arithmetic. All SQL operations use parameterized queries (`?` placeholders) and transactional boundaries so rejected transfers leave no partial state mutations.

### Package Layout

- `src/ledger_store/contracts.py` — Pydantic v2 data models (`AccountRecord`, `TransferReceipt`).
- `src/ledger_store/repository.py` — SQLite schema initialization and atomic ledger repository operations.
- `tests/test_ledger_store.py` — `pytest` unit test suite covering normal operations, validation errors, atomicity, and edge cases.

---

## 2. Public Module, Type, and Function Signatures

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
- **As a** backend service developer,
- **I want** to initialize the SQLite ledger schema idempotently on a provided `sqlite3.Connection`,
- **so that** accounts and transfer audit records are stored with database-level integrity constraints without failing on repeated startup calls.

### US-2: Account Creation
- **As a** ledger operator,
- **I want** to create named ledger accounts with a non-negative integer cent opening balance,
- **so that** every valid account starts with an exact, verifiable balance and invalid or duplicate accounts are rejected.

### US-3: Account Lookup
- **As a** reporting consumer,
- **I want** to fetch an account's current state as an `AccountRecord` by `account_id`,
- **so that** I can inspect exact cent balances and receive a descriptive `ValueError` when querying an unknown account.

### US-4: Atomic Fund Transfers
- **As a** payment processor,
- **I want** to execute atomic, idempotency-keyed (`tx_id`) integer-cent transfers between two distinct accounts,
- **so that** total cents are strictly conserved, duplicate or invalid transfers (non-positive amounts, self-transfers, unknown accounts, overdrafts) are rejected with `ValueError`, and no partial balance or transaction mutations ever persist.

### US-5: Strict Data Contracts & Security
- **As a** security-conscious platform engineer,
- **I want** all SQL statements to use parameterized `?` placeholders and all Pydantic models to reject unexpected fields and non-integer monetary inputs,
- **so that** SQL injection and malformed payloads cannot corrupt ledger state.

---

## 4. EARS Requirements

### Schema & Storage
- **REQ-001**: WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the required `accounts` and `transfers` tables (if they do not already exist) using parameterized/static DDL with primary keys, non-negative balance check constraints, and foreign key relationships so repeated invocations are idempotent.
- **REQ-002**: WHEN any database query or mutation is executed in `repository.py`, THE SYSTEM SHALL bind all dynamic values exclusively through SQLite `?` parameterized placeholders and SHALL NOT interpolate user-supplied strings into SQL statements.

### Data Contracts
- **REQ-003**: WHEN `AccountRecord` or `TransferReceipt` is instantiated or validated from external data, THE SYSTEM SHALL enforce exact field names (`account_id`, `balance_cents` for `AccountRecord`; `tx_id`, `sender_balance_cents`, `recipient_balance_cents`, `amount_cents` for `TransferReceipt`), enforce integer cent types without floating-point arithmetic, and reject unexpected extra fields.

### Account Management
- **REQ-004**: WHEN `create_account(conn, account_id, initial_cents)` is called with a non-empty `account_id` and `initial_cents >= 0` for an account that does not yet exist, THE SYSTEM SHALL persist the account atomically and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
- **REQ-005**: WHEN `create_account(conn, account_id, initial_cents)` is called with an empty or whitespace-only `account_id`, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-006**: WHEN `create_account(conn, account_id, initial_cents)` is called with `initial_cents < 0` (or a non-integer / boolean value), THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-007**: WHEN `create_account(conn, account_id, initial_cents)` is called with an `account_id` that already exists, THE SYSTEM SHALL raise `ValueError` without modifying the existing account.
- **REQ-008**: WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return an `AccountRecord` reflecting the current persisted `balance_cents`.
- **REQ-009**: WHEN `get_account(conn, account_id)` is called for an unknown or empty `account_id`, THE SYSTEM SHALL raise `ValueError`.

### Atomic Transfers
- **REQ-010**: WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with a non-empty unique `tx_id`, distinct existing `sender_id` and `recipient_id`, `amount_cents > 0` (exact `int`), and `sender.balance_cents >= amount_cents`, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record the transfer with `tx_id`, and return `TransferReceipt(tx_id=tx_id, sender_balance_cents=..., recipient_balance_cents=..., amount_cents=amount_cents)`.
- **REQ-011**: WHEN `transfer_cents` is called with `amount_cents <= 0` (or a non-integer / boolean value), THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-012**: WHEN `transfer_cents` is called with `sender_id == recipient_id` (self-transfer), THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-013**: WHEN `transfer_cents` is called with an empty/whitespace-only `tx_id`, `sender_id`, or `recipient_id`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-014**: WHEN `transfer_cents` is called where `sender_id` or `recipient_id` does not exist in `accounts`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-015**: WHEN `transfer_cents` is called with a `tx_id` that has already been recorded in `transfers`, THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-016**: WHEN `transfer_cents` is called where `sender.balance_cents < amount_cents` (overdraft), THE SYSTEM SHALL raise `ValueError` and leave all account balances and transfer records unchanged.
- **REQ-017**: WHEN any error occurs mid-transfer, THE SYSTEM SHALL roll back the entire SQLite transaction so neither sender balance, recipient balance, nor transfer history is partially mutated, conserving total cents across the ledger.

---

## 5. Acceptance Scenarios

#### Scenario: Initialize ledger schema idempotently
- **GIVEN** a fresh in-memory or file-backed `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called once and then called a second time
- **THEN** both calls succeed returning `None`, and the `accounts` and `transfers` tables exist without error.

#### Scenario: Create and retrieve an account with valid opening balance
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "alice", 10000)` is called and then `get_account(conn, "alice")` is called
- **THEN** both calls return `AccountRecord(account_id="alice", balance_cents=10000)`.

#### Scenario: Create an account with zero opening balance
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "bob", 0)` is called
- **THEN** the call returns `AccountRecord(account_id="bob", balance_cents=0)`.

#### Scenario: Reject account creation with empty account_id
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "", 500)` or `create_account(conn, "   ", 500)` is called
- **THEN** a `ValueError` is raised and no row is inserted into `accounts`.

#### Scenario: Reject account creation with negative initial balance
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "alice", -1)` is called
- **THEN** a `ValueError` is raised and no account `"alice"` exists in the database.

#### Scenario: Reject duplicate account creation
- **GIVEN** an initialized ledger database containing account `"alice"` with balance `1000`
- **WHEN** `create_account(conn, "alice", 2000)` is called
- **THEN** a `ValueError` is raised and `get_account(conn, "alice")` still reports `balance_cents == 1000`.

#### Scenario: Reject lookup of unknown account
- **GIVEN** an initialized ledger database without account `"ghost"`
- **WHEN** `get_account(conn, "ghost")` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Execute a valid atomic transfer conserving total cents
- **GIVEN** accounts `"alice"` (`balance_cents=5000`) and `"bob"` (`balance_cents=1500`)
- **WHEN** `transfer_cents(conn, "tx-001", "alice", "bob", 1250)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-001", sender_balance_cents=3750, recipient_balance_cents=2750, amount_cents=1250)`, `get_account(conn, "alice").balance_cents == 3750`, `get_account(conn, "bob").balance_cents == 2750`, and the sum of balances remains `6500`.

#### Scenario: Transfer exact full balance (draining sender to zero)
- **GIVEN** accounts `"alice"` (`balance_cents=1000`) and `"bob"` (`balance_cents=0`)
- **WHEN** `transfer_cents(conn, "tx-drain", "alice", "bob", 1000)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-drain", sender_balance_cents=0, recipient_balance_cents=1000, amount_cents=1000)`.

#### Scenario: Reject non-positive transfer amount
- **GIVEN** accounts `"alice"` (`balance_cents=5000`) and `"bob"` (`balance_cents=1000`)
- **WHEN** `transfer_cents(conn, "tx-zero", "alice", "bob", 0)` or `transfer_cents(conn, "tx-neg", "alice", "bob", -50)` is called
- **THEN** a `ValueError` is raised, neither balance changes, and neither `tx_id` is recorded.

#### Scenario: Reject self-transfer
- **GIVEN** account `"alice"` (`balance_cents=5000`)
- **WHEN** `transfer_cents(conn, "tx-self", "alice", "alice", 100)` is called
- **THEN** a `ValueError` is raised, `"alice"` still has `balance_cents == 5000`, and `"tx-self"` is not recorded.

#### Scenario: Reject transfer involving unknown sender or recipient
- **GIVEN** account `"alice"` (`balance_cents=5000`) and no account `"unknown"`
- **WHEN** `transfer_cents(conn, "tx-no-recip", "alice", "unknown", 100)` or `transfer_cents(conn, "tx-no-sender", "unknown", "alice", 100)` is called
- **THEN** a `ValueError` is raised, `"alice"` still has `balance_cents == 5000`, and no transfer row is committed.

#### Scenario: Reject duplicate tx_id without partial mutations
- **GIVEN** accounts `"alice"` (`balance_cents=5000`) and `"bob"` (`balance_cents=1000`) and a completed transfer `"tx-dup"` of `500` cents from `"alice"` to `"bob"`
- **WHEN** `transfer_cents(conn, "tx-dup", "alice", "bob", 500)` is called a second time
- **THEN** a `ValueError` is raised and balances remain `4500` (`"alice"`) and `1500` (`"bob"`).

#### Scenario: Reject overdraft without partial mutations
- **GIVEN** accounts `"alice"` (`balance_cents=500`) and `"bob"` (`balance_cents=1000`)
- **WHEN** `transfer_cents(conn, "tx-overdraft", "alice", "bob", 501)` is called
- **THEN** a `ValueError` is raised, `"alice"` remains at `500`, `"bob"` remains at `1000`, and `"tx-overdraft"` is not recorded.

#### Scenario: SQL injection resilience via parameterized queries
- **GIVEN** an initialized ledger database with account `"alice"` (`balance_cents=1000`)
- **WHEN** `create_account(conn, "bob'; DROP TABLE accounts; --", 200)` and `get_account(conn, "bob'; DROP TABLE accounts; --")` are called
- **THEN** the account is stored and retrieved literally by that string identifier, the `accounts` table remains intact, and `"alice"` still has `balance_cents == 1000`.

#### Scenario: Reject unexpected extra fields on Pydantic models
- **GIVEN** the `AccountRecord` and `TransferReceipt` contract models
- **WHEN** `AccountRecord.model_validate({"account_id": "alice", "balance_cents": 100, "extra_field": True})` or `TransferReceipt.model_validate({"tx_id": "t1", "sender_balance_cents": 50, "recipient_balance_cents": 150, "amount_cents": 50, "unexpected": 1})` is called
- **THEN** Pydantic raises a `ValidationError`.
