# Specification: `ledger_store` SQLite Ledger Package

## 1. Overview
The `ledger_store` package provides a type-safe, transactional SQLite-backed ledger for managing integer-cent account balances and atomic peer-to-peer transfers.

### Target Layout & Public API Signatures
- `src/ledger_store/__init__.py`
- `src/ledger_store/contracts.py`
  - `class AccountRecord(BaseModel):`
    - `account_id: str`
    - `balance_cents: int`
  - `class TransferReceipt(BaseModel):`
    - `tx_id: str`
    - `sender_balance_cents: int`
    - `recipient_balance_cents: int`
    - `amount_cents: int`
- `src/ledger_store/repository.py`
  - `init_ledger_schema(conn: sqlite3.Connection) -> None`
  - `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
  - `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
  - `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
- `tests/test_ledger_store.py`

---

## 2. User Stories

### US-1: Ledger Schema Initialization
As a backend engineer, I want to initialize the SQLite ledger schema idempotently, so that accounts and transfer records can be persisted reliably across restarts.

### US-2: Account Creation & Retrieval
As a ledger operator, I want to create accounts with validated initial integer-cent balances and retrieve their current state, so that invalid or duplicate accounts are rejected immediately.

### US-3: Atomic Cent Transfers
As a payment service developer, I want to execute atomic cent transfers between distinct accounts with idempotent transaction IDs, so that balances are strictly conserved and partial mutations never occur on failure.

---

## 3. EARS Requirements

- **REQ-1 (Schema Initialization):** WHEN `init_ledger_schema(conn)` is called, THE SYSTEM SHALL create the required `accounts` and `transfers` tables (if they do not already exist) using exact `INTEGER` cent columns and uniqueness constraints on `account_id` and `tx_id`.
- **REQ-2 (Account Creation Validation):** WHEN `create_account(conn, account_id, initial_cents)` is called with an empty/whitespace-only `account_id`, a negative `initial_cents` (`< 0`), or an `account_id` that already exists, THE SYSTEM SHALL raise `ValueError` without modifying the database.
- **REQ-3 (Account Creation Success):** WHEN `create_account(conn, account_id, initial_cents)` is called with valid, non-duplicate inputs, THE SYSTEM SHALL persist the account using parameterized SQL (`?`) and return an `AccountRecord(account_id=..., balance_cents=...)`.
- **REQ-4 (Account Retrieval):** WHEN `get_account(conn, account_id)` is called for an existing account, THE SYSTEM SHALL return `AccountRecord`; WHEN `account_id` is empty or does not exist, THE SYSTEM SHALL raise `ValueError`.
- **REQ-5 (Transfer Input Validation):** WHEN `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)` is called with an empty `tx_id`, empty `sender_id` or `recipient_id`, `amount_cents <= 0`, or `sender_id == recipient_id`, THE SYSTEM SHALL raise `ValueError` without mutating any table.
- **REQ-6 (Transfer Integrity & Atomicity):** WHEN `transfer_cents` is called with an unknown `sender_id` or `recipient_id`, a duplicate `tx_id`, or `amount_cents` exceeding the sender's `balance_cents` (overdraft), THE SYSTEM SHALL roll back any pending changes and raise `ValueError` with zero partial mutations.
- **REQ-7 (Transfer Execution & Conservation):** WHEN `transfer_cents` succeeds, THE SYSTEM SHALL atomically debit `sender_id` by `amount_cents`, credit `recipient_id` by `amount_cents`, record `tx_id`, and return `TransferReceipt(tx_id=..., sender_balance_cents=..., recipient_balance_cents=..., amount_cents=...)`.
- **REQ-8 (Exact Arithmetic & Parameterized SQL):** THE SYSTEM SHALL use exact integer arithmetic (`int`) for all cent calculations and parameterized SQL placeholders (`?`) for every query.

---

## 4. Acceptance Scenarios

#### Scenario: Initialize schema idempotently
- **GIVEN** an open `sqlite3.Connection`
- **WHEN** `init_ledger_schema(conn)` is called multiple times
- **THEN** the `accounts` and `transfers` tables exist without error and existing data is preserved.

#### Scenario: Create and retrieve an account
- **GIVEN** an initialized ledger database
- **WHEN** `create_account(conn, "alice", 1000)` is called followed by `get_account(conn, "alice")`
- **THEN** both calls return `AccountRecord(account_id="alice", balance_cents=1000)`.

#### Scenario: Reject invalid or duplicate account creation
- **GIVEN** an initialized ledger database containing account `"alice"`
- **WHEN** `create_account` is called with `account_id=""`, `initial_cents=-1`, or duplicate `account_id="alice"`
- **THEN** `ValueError` is raised and the existing `"alice"` balance remains unchanged.

#### Scenario: Reject retrieval of unknown account
- **GIVEN** an initialized ledger database
- **WHEN** `get_account(conn, "nonexistent")` is called
- **THEN** `ValueError` is raised.

#### Scenario: Execute valid atomic transfer
- **GIVEN** `"alice"` has `1000` cents and `"bob"` has `250` cents
- **WHEN** `transfer_cents(conn, "tx-1", "alice", "bob", 400)` is called
- **THEN** it returns `TransferReceipt(tx_id="tx-1", sender_balance_cents=600, recipient_balance_cents=650, amount_cents=400)` and `get_account` reflects `600` and `650` respectively.

#### Scenario: Reject invalid transfers without partial mutations
- **GIVEN** `"alice"` has `1000` cents, `"bob"` has `250` cents, and `"tx-1"` was already committed
- **WHEN** `transfer_cents` is called with `amount_cents <= 0`, `sender_id == recipient_id`, an unknown sender or recipient, duplicate `tx_id="tx-1"`, or `amount_cents > sender_balance_cents` (overdraft)
- **THEN** `ValueError` is raised and both `"alice"` and `"bob"` retain their exact prior balances.
