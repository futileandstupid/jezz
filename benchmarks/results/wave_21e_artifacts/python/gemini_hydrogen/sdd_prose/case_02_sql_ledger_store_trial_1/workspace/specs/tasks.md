# tasks.md
# Implementation Tasks: SQLite Ledger Store (`ledger_store`)

## Phase 1: Package Setup & Data Contracts

- [x] 1.1 Create package initialization file `src/ledger_store/__init__.py` exporting public contracts and repository functions.
- [x] 1.2 Implement `src/ledger_store/contracts.py` with Python 3.14 type annotations and `pydantic.BaseModel` definitions for `AccountRecord(account_id: str, balance_cents: int)` and `TransferReceipt(tx_id: str, sender_balance_cents: int, recipient_balance_cents: int, amount_cents: int)`.

## Phase 2: Validation Helpers & Schema Initialization

- [x] 2.1 Implement `_validate_non_empty_id(value: str, field_name: str) -> str` and `_validate_exact_int(value: int, field_name: str) -> int` (rejecting `float` and `bool`) in `src/ledger_store/repository.py`.
- [x] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` to enable `PRAGMA foreign_keys = ON`, idempotently create `accounts` and `transfers` tables with `CREATE TABLE IF NOT EXISTS` and `CHECK` / `FOREIGN KEY` constraints, and commit.

## Phase 3: Account Lifecycle Operations

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized SQL (`?`), rejecting empty/whitespace `account_id`, negative or non-exact-int `initial_cents`, and duplicate `account_id` (`sqlite3.IntegrityError` rolled back and raised as `ValueError`).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using parameterized SQL (`?`), validating `account_id` and raising `ValueError` when the account does not exist.

## Phase 4: Atomic Cent Transfers

- [x] 4.1 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with pre-transaction validation for non-empty IDs, distinct `sender_id` and `recipient_id`, and `amount_cents > 0` as an exact integer.
- [x] 4.2 Wrap `transfer_cents` balance lookups, duplicate `tx_id` check, overdraft check (`sender_balance < amount_cents`), exact integer debit/credit updates, and `transfers` insertion in an atomic transaction (`BEGIN IMMEDIATE` / `commit` / `rollback` on any `ValueError` or `sqlite3.Error`) returning `TransferReceipt`.

## Phase 5: Unit Tests & Verification

- [x] 5.1 Create `tests/test_ledger_store.py` with `pytest` tests verifying idempotent `init_ledger_schema`, valid `create_account` / `get_account`, and `ValueError` on empty/whitespace/duplicate/negative/non-integer account inputs and unknown lookups.
- [x] 5.2 Add `pytest` tests in `tests/test_ledger_store.py` verifying valid `transfer_cents` execution, cent conservation, and atomic zero-mutation rejection for `amount_cents <= 0`, `float`/`bool` amounts, empty `tx_id`, self-transfers, unknown sender/recipient, duplicate `tx_id`, and overdrafts.
- [x] 5.3 Run `pytest` on `tests/test_ledger_store.py` and verify all tests pass.
