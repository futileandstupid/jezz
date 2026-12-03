# Implementation Tasks: `ledger_store` SQLite Ledger Package

## 1. Package Setup & Data Contracts

- [x] 1.1 Create `src/ledger_store/contracts.py` implementing `AccountRecord` (`account_id: str`, `balance_cents: int`) and `TransferReceipt` (`tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, `amount_cents: int`) as Pydantic v2 `BaseModel` subclasses with `model_config = ConfigDict(extra="forbid", strict=True)` (REQ-003).
- [x] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` in `__all__`.

## 2. Schema, Validation Helpers & Atomic Transactions

- [x] 2.1 In `src/ledger_store/repository.py`, implement the `_atomic_savepoint(conn: sqlite3.Connection, name: str = "ledger_op") -> Iterator[None]` context manager using `SAVEPOINT`, `ROLLBACK TO SAVEPOINT`, and `RELEASE SAVEPOINT` to guarantee full rollback on any exception (REQ-017).
- [x] 2.2 In `src/ledger_store/repository.py`, implement `_validate_non_empty_id(value: str, field_name: str) -> str` and `_validate_exact_int(value: int, field_name: str, *, min_value: int) -> int` helpers rejecting non-strings, empty/whitespace strings, `bool`, `float`, and below-minimum values with descriptive `ValueError` exceptions (REQ-005, REQ-006, REQ-011, REQ-013).
- [x] 2.3 In `src/ledger_store/repository.py`, implement `init_ledger_schema(conn: sqlite3.Connection) -> None` to enable `PRAGMA foreign_keys = ON` (when not in a transaction) and execute idempotent `CREATE TABLE IF NOT EXISTS` DDL for `accounts` and `transfers` with primary keys, foreign keys, integer `typeof(...)` checks, `balance_cents >= 0`, `amount_cents > 0`, and `sender_id != recipient_id` constraints (REQ-001).

## 3. Repository Operations

- [x] 3.1 In `src/ledger_store/repository.py`, implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` with input validation, parameterized `?` SQL inside `_atomic_savepoint`, and `sqlite3.IntegrityError` translation to `ValueError` on duplicate accounts (REQ-002, REQ-004, REQ-005, REQ-006, REQ-007).
- [x] 3.2 In `src/ledger_store/repository.py`, implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` with input validation, parameterized `?` SQL lookup, and descriptive `ValueError` when the account does not exist (REQ-002, REQ-008, REQ-009).
- [x] 3.3 In `src/ledger_store/repository.py`, implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` validating all IDs, rejecting self-transfers and non-positive/non-integer amounts, and executing inside `_atomic_savepoint` with parameterized `?` SQL to reject duplicate `tx_id`, unknown sender/recipient, and overdrafts while atomically conserving integer cents across `transfers` and `accounts` (REQ-002, REQ-010 through REQ-017).

## 4. Unit Testing & Verification

- [x] 4.1 Create `tests/test_ledger_store.py` with an in-memory `sqlite3.Connection` fixture initialized via `init_ledger_schema(conn)` and add tests verifying idempotent repeated `init_ledger_schema` calls (REQ-001).
- [x] 4.2 Add unit tests in `tests/test_ledger_store.py` verifying `AccountRecord` and `TransferReceipt` enforce exact fields/integer types and raise `pydantic.ValidationError` on unexpected extra fields, floats, or booleans (REQ-003).
- [x] 4.3 Add unit tests in `tests/test_ledger_store.py` for `create_account` and `get_account` covering positive and zero opening balances, empty/whitespace `account_id`, negative/float/boolean `initial_cents`, duplicate `account_id`, and unknown `account_id` lookup (REQ-004 through REQ-009).
- [x] 4.4 Add unit tests in `tests/test_ledger_store.py` for `transfer_cents` covering valid transfers, full-balance drain to zero, multi-hop cent conservation, non-positive/float/boolean amounts, self-transfers, empty/whitespace IDs, unknown sender/recipient, duplicate `tx_id`, and overdrafts, verifying zero partial mutations on every rejected call (REQ-010 through REQ-016).
- [x] 4.5 Add unit tests in `tests/test_ledger_store.py` verifying mid-transfer rollback atomicity via a SQLite `BEFORE UPDATE` trigger aborting recipient credit and SQL injection resilience with SQL metacharacters in identifiers (REQ-002, REQ-017).
- [x] 4.6 Execute `pytest` on `tests/test_ledger_store.py` and confirm all unit tests pass cleanly.