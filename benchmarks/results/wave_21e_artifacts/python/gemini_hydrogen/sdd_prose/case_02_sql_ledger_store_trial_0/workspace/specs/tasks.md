# tasks.md
# Implementation Tasks: SQLite Ledger Package (`ledger_store`)

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create the `src/ledger_store/` package directory and `src/ledger_store/__init__.py` exporting the public API.
- [x] 1.2 Implement `src/ledger_store/contracts.py` defining `AccountRecord` and `TransferReceipt` as `pydantic.BaseModel` subclasses with `ConfigDict(extra="forbid")` and Python 3.14 type annotations (`account_id: str`, `balance_cents: int`, `tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, `amount_cents: int`).

## Phase 2: Repository Schema & Validation Helpers

- [x] 2.1 Implement internal validation and query helpers in `src/ledger_store/repository.py`: `_validate_identifier`, `_validate_exact_int` (rejecting `bool`, `float`, and out-of-range values with `ValueError`), and `_fetch_account_balance` (using parameterized `?` SQL).
- [x] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` to enable `PRAGMA foreign_keys = ON` and idempotently create the `accounts` and `transfers` tables with `CHECK` and `REFERENCES` constraints.

## Phase 3: Account Management & Atomic Transfers

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized SQL (`?`), raising `ValueError` on invalid inputs or `sqlite3.IntegrityError` (duplicate `account_id`).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using `_validate_identifier` and `_fetch_account_balance`, raising `ValueError` for unknown or invalid IDs.
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with pre-transaction validation (non-empty IDs, distinct `sender_id` and `recipient_id`, `amount_cents >= 1` exact integer) and transactional atomicity (`BEGIN IMMEDIATE` / `SAVEPOINT transfer_sp`) checking `tx_id` uniqueness, account existence, and sufficient funds, rolling back cleanly on any failure.

## Phase 4: Unit Testing & Verification

- [x] 4.1 Create `tests/test_ledger_store.py` with `pytest` tests verifying `AccountRecord` and `TransferReceipt` validation (including `extra="forbid"`) and idempotent `init_ledger_schema` execution.
- [x] 4.2 Add `pytest` tests for `create_account` and `get_account` covering valid creation (`0` and positive cents), retrieval, and `ValueError` rejections for empty/whitespace IDs, negative/`bool`/`float` amounts, duplicate accounts, and unknown accounts.
- [x] 4.3 Add `pytest` tests for `transfer_cents` covering valid transfers, strict cent conservation, and rollback/no-mutation guarantees on `amount_cents <= 0`, `bool`/`float` amounts, self-transfers, duplicate `tx_id`, unknown sender/recipient, overdrafts, and mid-transaction SQLite failures.
- [x] 4.4 Run `pytest` on `tests/test_ledger_store.py` and verify all tests pass with zero failures or skipped assertions.
