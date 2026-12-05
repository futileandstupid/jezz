# Tasks: `ledger_store` SQLite Ledger Package

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/ledger_store/contracts.py` defining `AccountRecord(BaseModel)` (`account_id: str`, `balance_cents: int`) and `TransferReceipt(BaseModel)` (`tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, `amount_cents: int`) with `ConfigDict(extra="forbid", frozen=True, strict=True)` and field constraints (`min_length=1`, `ge=0`, `gt=0`).
- [x] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` in `__all__`.

## Phase 2: Database Schema & Core Helpers

- [x] 2.1 In `src/ledger_store/repository.py`, implement shared validation helpers `_require_non_empty_id(value: str, field_name: str) -> str` and `_require_exact_int(value: int, field_name: str, *, min_value: int) -> int` (rejecting `bool`, `float`, and out-of-range values with `ValueError`).
- [x] 2.2 In `src/ledger_store/repository.py`, implement the `_atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]` context manager using `BEGIN IMMEDIATE` or `SAVEPOINT` with rollback on exception.
- [x] 2.3 In `src/ledger_store/repository.py`, implement `init_ledger_schema(conn: sqlite3.Connection) -> None` to idempotently create the `accounts` and `transfers` tables with `INTEGER` cent columns, `CHECK` constraints, `PRIMARY KEY` uniqueness on `account_id` and `tx_id`, and foreign key references.

## Phase 3: Ledger Repository Operations

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized SQL (`?`), validating inputs, catching `sqlite3.IntegrityError` on duplicate `account_id` to raise `ValueError`, and returning `AccountRecord`.
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using parameterized SQL (`?`), validating `account_id`, raising `ValueError` when missing, and returning `AccountRecord`.
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with full input validation (non-empty IDs, distinct `sender_id` and `recipient_id`, exact `int` `amount_cents >= 1`), atomic balance checks (missing accounts, overdraft), duplicate `tx_id` rejection via `sqlite3.IntegrityError`, exact integer balance updates, and `TransferReceipt` return.

## Phase 4: Unit Testing & Verification

- [x] 4.1 Create `tests/test_ledger_store.py` with tests for idempotent `init_ledger_schema` execution and preservation of existing data (REQ-1).
- [x] 4.2 Add unit tests for `create_account` and `get_account` covering valid `0` and positive cent balances, empty/whitespace IDs, negative `initial_cents`, `bool`/`float` inputs, duplicate `account_id`, and unknown `account_id` (REQ-2, REQ-3, REQ-4).
- [x] 4.3 Add unit tests for `transfer_cents` covering valid atomic transfers, strict conservation of total cents, and `TransferReceipt` / `get_account` balance verification (REQ-7, REQ-8).
- [x] 4.4 Add unit tests for `transfer_cents` failure modes verifying `ValueError` and zero partial DB mutations on `amount_cents <= 0`, `bool`/`float` amounts, `sender_id == recipient_id`, unknown sender or recipient, duplicate `tx_id`, and overdrafts (REQ-5, REQ-6).
- [x] 4.5 Add unit tests verifying `AccountRecord` and `TransferReceipt` enforce `extra="forbid"` and strict type validation.
- [x] 4.6 Run `pytest` on `tests/test_ledger_store.py` and verify all tests pass.