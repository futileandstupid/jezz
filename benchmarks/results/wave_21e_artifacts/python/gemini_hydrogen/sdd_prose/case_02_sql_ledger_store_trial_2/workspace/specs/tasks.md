# Tasks: `ledger_store` SQLite Ledger Package

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/ledger_store/__init__.py` and `src/ledger_store/contracts.py` with `ConfigDict(extra="forbid", strict=True)` and `_reject_empty_str` helper.
- [x] 1.2 Implement `AccountRecord(BaseModel)` in `src/ledger_store/contracts.py` with `account_id: str` and `balance_cents: StrictInt` plus validators rejecting empty/whitespace IDs and negative balances.
- [x] 1.3 Implement `TransferReceipt(BaseModel)` in `src/ledger_store/contracts.py` with `tx_id: str`, `sender_balance_cents: StrictInt`, `recipient_balance_cents: StrictInt`, and `amount_cents: StrictInt` plus validators enforcing non-empty `tx_id`, non-negative balances, and `amount_cents > 0`.

## Phase 2: Repository Helpers & Schema Initialization

- [x] 2.1 Implement internal validation and transaction helpers in `src/ledger_store/repository.py`: `_validate_identifier`, `_validate_exact_int` (rejecting `bool`, `float`, and non-`int` values), and `_atomic_transaction` (handling `SAVEPOINT` vs. `BEGIN IMMEDIATE` and rollback on exception).
- [x] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` to validate `conn`, enable `PRAGMA foreign_keys = ON`, and idempotently create `accounts` and `transfers` tables with `CHECK`, `PRIMARY KEY`, and `REFERENCES` constraints.

## Phase 3: Account & Transfer Operations

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized SQL (`?`), rejecting empty/whitespace `account_id`, negative or non-exact-int `initial_cents`, and duplicate `account_id` (`sqlite3.IntegrityError` -> `ValueError`).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using parameterized SQL (`?`), raising `ValueError` for empty/whitespace or unknown `account_id`.
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with pre-validation (non-empty IDs, no self-transfers, exact `int` `amount_cents > 0`), atomic balance lookup, overdraft protection, `INSERT INTO transfers` duplicate `tx_id` enforcement, exact `int` debit/credit updates, and `TransferReceipt` return.

## Phase 4: Verification & Unit Tests (`tests/test_ledger_store.py`)

- [x] 4.1 Write `pytest` tests in `tests/test_ledger_store.py` verifying idempotent `init_ledger_schema` execution and table/constraint creation.
- [x] 4.2 Write `pytest` tests verifying `create_account` and `get_account` normal flows (including `0` initial cents) and error handling for empty/whitespace IDs, negative/non-`int` (`float`/`bool`) amounts, duplicate accounts, and unknown accounts without partial mutations.
- [x] 4.3 Write `pytest` tests verifying `transfer_cents` atomic execution, exact integer cent conservation, and rollback with zero partial mutations on invalid `amount_cents <= 0`, `float`/`bool` amounts, empty `tx_id`, self-transfers, unknown sender/recipient, duplicate `tx_id`, and overdraft (`amount_cents > sender_balance`).
- [x] 4.4 Write `pytest` tests verifying `AccountRecord` and `TransferReceipt` reject unexpected extra fields (`extra="forbid"`) and `float`/`bool` cent values (`strict=True`).
- [x] 4.5 Run `pytest` on `tests/test_ledger_store.py` and confirm all tests pass with zero failures or skipped assertions.
