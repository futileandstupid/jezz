# tasks.md
# Implementation & Verification Tasks: `ledger_store` SQLite Ledger Package

## Phase 1: Package Layout & Contracts
- [x] 1.1 Create the package and test directory structure (`src/ledger_store/__init__.py`, `src/ledger_store/contracts.py`, `src/ledger_store/repository.py`, `tests/test_ledger_store.py`) and export public symbols in `src/ledger_store/__init__.py`.
- [x] 1.2 Implement `AccountRecord(BaseModel)` in `src/ledger_store/contracts.py` with `model_config = ConfigDict(extra="forbid")`, `account_id: str`, and `balance_cents: int` (`REQ-2`).
- [x] 1.3 Implement `TransferReceipt(BaseModel)` in `src/ledger_store/contracts.py` with `model_config = ConfigDict(extra="forbid")`, `tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, and `amount_cents: int` (`REQ-2`).

## Phase 2: Validation Helpers, Transaction Context & Schema
- [x] 2.1 Implement `_validate_non_empty_id(value: str, field_name: str) -> str` in `src/ledger_store/repository.py` to reject non-strings and empty/whitespace-only identifiers with a descriptive `ValueError` (`REQ-5`, `REQ-9`, `REQ-11`).
- [x] 2.2 Implement `_validate_cent_amount(value: int, field_name: str, *, allow_zero: bool) -> int` in `src/ledger_store/repository.py` to reject `bool`, `float`, non-`int`, and negative/non-positive cent amounts with `ValueError` (`REQ-3`, `REQ-6`, `REQ-12`).
- [x] 2.3 Implement `_ledger_transaction(conn: sqlite3.Connection)` context manager in `src/ledger_store/repository.py` using `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` when `conn.in_transaction` is `False` and `SAVEPOINT ledger_op` / `RELEASE SAVEPOINT ledger_op` / `ROLLBACK TO SAVEPOINT ledger_op` when nested (`REQ-17`).
- [x] 2.4 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` enabling `PRAGMA foreign_keys = ON` and idempotently creating `accounts` and `transfers` tables with `PRIMARY KEY`, `FOREIGN KEY`, and `CHECK` constraints (`REQ-1`, `REQ-3`).

## Phase 3: Ledger Repository Operations
- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized SQL (`?`), translating `sqlite3.IntegrityError` into `ValueError` without mutating existing rows (`REQ-4`, `REQ-5`, `REQ-6`, `REQ-7`).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using parameterized SQL (`?`) and raising `ValueError` when `account_id` is empty or does not exist (`REQ-8`, `REQ-9`).
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with fail-fast input validation, distinct-account check, duplicate `tx_id` check, account existence lookup, overdraft guard, atomic parameterized `UPDATE`/`INSERT` statements inside `_ledger_transaction(conn)`, and exact integer `TransferReceipt` return (`REQ-3`, `REQ-10`–`REQ-17`).

## Phase 4: Unit Tests & Verification
- [x] 4.1 Write `pytest` tests in `tests/test_ledger_store.py` verifying idempotent `init_ledger_schema(conn)` execution (`REQ-1`) and `pydantic.ValidationError` on unexpected fields for `AccountRecord` and `TransferReceipt` (`REQ-2`).
- [x] 4.2 Write `pytest` tests in `tests/test_ledger_store.py` for `create_account` and `get_account` covering `0` and positive balances, empty/whitespace `account_id`, negative `initial_cents`, `bool`/`float` cent inputs, duplicate `account_id` preservation, and unknown account lookup (`REQ-3`–`REQ-9`).
- [x] 4.3 Write `pytest` tests in `tests/test_ledger_store.py` for `transfer_cents` covering valid atomic transfers, exact total cent conservation across multi-hop transfers, non-positive amounts (`0`, negative), self-transfer, missing sender/recipient, duplicate `tx_id`, overdrafts (`balance + 1`), and `bool`/`float` amounts (`REQ-10`–`REQ-16`).
- [x] 4.4 Write a `pytest` test in `tests/test_ledger_store.py` simulating a mid-transfer SQLite failure (e.g., via a trigger on `transfers` `INSERT`) to verify complete rollback with zero partial balance mutations (`REQ-17`), and run `pytest` to confirm the full suite passes.
