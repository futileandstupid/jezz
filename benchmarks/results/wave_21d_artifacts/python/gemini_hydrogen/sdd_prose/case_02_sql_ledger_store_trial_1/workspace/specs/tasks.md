# tasks.md
# Implementation Tasks: `ledger_store` SQLite Ledger Package

## 1. Package Structure & Data Contracts

- [x] 1.1 Create `src/ledger_store/__init__.py` as the package marker and export public symbols (`AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, `transfer_cents`).
- [x] 1.2 Implement `src/ledger_store/contracts.py` with `AccountRecord(BaseModel)` and `TransferReceipt(BaseModel)` using `ConfigDict(extra="forbid", frozen=True)` and `StrictInt` for all cent fields (`balance_cents`, `sender_balance_cents`, `recipient_balance_cents`, `amount_cents`).

## 2. Validation Helpers & Schema Initialization

- [x] 2.1 Implement cohesive input validation helpers in `src/ledger_store/repository.py`: `_validate_non_empty_id(value: str, field_name: str) -> str` and `_validate_int_cents(value: int, field_name: str, *, min_value: int) -> int` (explicitly rejecting `bool`, `float`, and out-of-range values with `ValueError`).
- [x] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` to validate the connection, enable `PRAGMA foreign_keys = ON;`, and idempotently create the `accounts` and `transfers` tables (`CREATE TABLE IF NOT EXISTS`) with `CHECK` and `PRIMARY KEY` / `FOREIGN KEY` constraints.

## 3. Account Lifecycle & Atomic Transfer Operations

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized SQL (`?`), catching `sqlite3.IntegrityError` on duplicate `account_id` to raise `ValueError` without modifying existing rows.
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using parameterized SQL (`?`), raising `ValueError` for invalid or missing `account_id`.
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with pre-transaction validation (non-empty IDs, `sender_id != recipient_id`, `amount_cents >= 1`), explicit transaction handling, parameterized SQL (`?`), balance sufficiency check, duplicate `tx_id` rejection, exact integer arithmetic, full `conn.rollback()` on any error, and `TransferReceipt` construction on commit.

## 4. Unit Testing (`tests/test_ledger_store.py`)

- [x] 4.1 Add `pytest` fixtures for in-memory (`:memory:`) and file-backed (`tmp_path`) initialized SQLite connections.
- [x] 4.2 Add unit tests for `contracts.py` verifying `StrictInt` rejection of `bool`/`float`, `extra="forbid"` rejection of unexpected fields, and `frozen=True` immutability.
- [x] 4.3 Add unit tests for `init_ledger_schema` verifying idempotent repeated calls and preservation of existing account and transfer rows.
- [x] 4.4 Add unit tests for `create_account` and `get_account` covering zero and positive initial balances, empty/whitespace IDs, negative/bool/float balances, duplicate `account_id`, and unknown account lookup.
- [x] 4.5 Add unit tests for `transfer_cents` covering successful atomic transfers, total cent conservation, non-positive amounts (`0`, `-50`), self-transfer, missing sender or recipient, duplicate `tx_id`, overdraft (`balance + 1`), and mid-transfer SQL failure rollback verification.

## 5. Verification

- [x] 5.1 Run `pytest` on `tests/test_ledger_store.py` and verify all tests pass with zero failures or skipped assertions.
