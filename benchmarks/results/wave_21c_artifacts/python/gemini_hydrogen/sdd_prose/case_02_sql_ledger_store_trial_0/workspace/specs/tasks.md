# tasks.md
# Implementation Tasks: `ledger_store` SQLite Ledger Package

## Phase 1: Package Layout & Data Contracts

- [x] 1.1 Initialize the `src/ledger_store/` package (`src/ledger_store/__init__.py`) and placeholder modules `src/ledger_store/contracts.py`, `src/ledger_store/repository.py`, and `tests/test_ledger_store.py` targeting Python 3.14.
- [x] 1.2 Implement `AccountRecord` and `TransferReceipt` in `src/ledger_store/contracts.py` as `pydantic.BaseModel` classes with `model_config = ConfigDict(extra="forbid", strict=True)` and exact `str` / `int` cent fields.

## Phase 2: Validation & Transaction Helpers

- [x] 2.1 Implement `_validate_non_empty_id(value: str, field_name: str) -> str` in `src/ledger_store/repository.py` to reject non-`str` or empty/whitespace-only identifiers with a descriptive `ValueError`.
- [x] 2.2 Implement `_validate_exact_int(value: int, field_name: str, *, allow_zero: bool) -> int` in `src/ledger_store/repository.py` to reject `bool`, `float`, and non-`int` values as well as out-of-range amounts (`< 0` or `<= 0`) with `ValueError` (REQ-15, Article III).
- [x] 2.3 Implement the `_atomic_unit(conn: sqlite3.Connection)` context manager in `src/ledger_store/repository.py` using `SAVEPOINT` (when `conn.in_transaction` is `True`) or `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` (when `conn.in_transaction` is `False`) to guarantee atomic execution and full rollback on exceptions.

## Phase 3: Schema Initialization & Account Lifecycle

- [x] 3.1 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` inside `_atomic_unit(conn)` using `CREATE TABLE IF NOT EXISTS` for `accounts` (`CHECK (balance_cents >= 0)`) and `transfers` (`CHECK (amount_cents > 0)` and foreign keys) (REQ-01, REQ-02).
- [x] 3.2 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using `_validate_non_empty_id`, `_validate_exact_int(..., allow_zero=True)`, parameterized `INSERT INTO accounts ... VALUES (?, ?)`, and `sqlite3.IntegrityError` translation to `ValueError` on duplicate `account_id` (REQ-03, REQ-04, REQ-05, REQ-06).
- [x] 3.3 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using `_validate_non_empty_id`, parameterized `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?`, and `ValueError` when no row is found (REQ-07, REQ-08).

## Phase 4: Atomic Cent Transfers

- [x] 4.1 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` in `src/ledger_store/repository.py` with:
  - Input validation for `tx_id`, `sender_id`, `recipient_id`, `amount_cents > 0`, and `sender_id != recipient_id` (REQ-10, REQ-11).
  - Inside `_atomic_unit(conn)`, parameterized idempotency check against `transfers` for duplicate `tx_id` (REQ-13).
  - Parameterized `SELECT balance_cents` lookup for `sender_id` and `recipient_id`, raising `ValueError` if either is missing (REQ-12).
  - Overdraft check (`sender_balance < amount_cents`) raising `ValueError` and rolling back before any mutation (REQ-14).
  - Exact integer arithmetic (`sender_balance - amount_cents`, `recipient_balance + amount_cents`), parameterized `UPDATE accounts` for both accounts, parameterized `INSERT INTO transfers`, and `TransferReceipt` return value (REQ-09, REQ-15).

## Phase 5: Unit Testing & Verification

- [x] 5.1 Add `pytest` unit tests in `tests/test_ledger_store.py` verifying `AccountRecord` and `TransferReceipt` reject unexpected extra fields (`pydantic.ValidationError`) and non-integer (`float`, `bool`) values.
- [x] 5.2 Add `pytest` unit tests for `init_ledger_schema` verifying idempotent repeated calls and preservation of existing account and transfer rows (REQ-01, REQ-02).
- [x] 5.3 Add `pytest` unit tests for `create_account` and `get_account` covering valid `0` and positive balances, empty/whitespace IDs, negative/`float`/`bool` `initial_cents`, duplicate `account_id`, and unknown `account_id` (REQ-03 through REQ-08).
- [x] 5.4 Add `pytest` unit tests for `transfer_cents` covering valid atomic transfers, strict cent conservation across accounts, `amount_cents <= 0`, `float`/`bool` amounts, empty/whitespace `tx_id`, self-transfers, unknown sender/recipient, duplicate `tx_id`, and overdrafts with post-failure balance and `transfers` table invariance checks (REQ-09 through REQ-15).
- [x] 5.5 Execute `pytest tests/test_ledger_store.py` and confirm all unit tests pass without skipped or relaxed assertions.
