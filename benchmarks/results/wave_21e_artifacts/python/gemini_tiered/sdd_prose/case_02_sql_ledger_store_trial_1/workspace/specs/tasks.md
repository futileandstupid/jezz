# Implementation & Verification Tasks: `ledger_store`

## 1. Package Scaffolding & Data Contracts

- [x] 1.1 Create `src/ledger_store/contracts.py` defining `AccountRecord` and `TransferReceipt` as Pydantic v2 `BaseModel` classes with `ConfigDict(extra="forbid")` and exact `int` cent fields (`balance_cents`, `sender_balance_cents`, `recipient_balance_cents`, `amount_cents`) (REQ-3, REQ-4).
- [x] 1.2 Create `src/ledger_store/__init__.py` exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` via `__all__`.

## 2. Repository Helpers & Schema Initialization

- [x] 2.1 Implement `_validate_identifier(value, field_name)` and `_validate_cents(value, field_name, *, allow_zero)` in `src/ledger_store/repository.py`, rejecting empty/whitespace strings, `bool`, non-`int` types (including `float`), and out-of-range cent values with descriptive `ValueError` exceptions (REQ-3, REQ-6, REQ-7, REQ-10, REQ-13, REQ-14).
- [x] 2.2 Implement the `_atomic(conn)` context manager in `src/ledger_store/repository.py` supporting both standalone transactions (`with conn:`) and nested savepoints (`SAVEPOINT ledger_tx` / `RELEASE SAVEPOINT` / `ROLLBACK TO SAVEPOINT`) to guarantee zero partial mutations on failure (REQ-19).
- [x] 2.3 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` enabling `PRAGMA foreign_keys = ON` and executing idempotent `CREATE TABLE IF NOT EXISTS` DDL for `accounts` and `transfers` with primary keys, foreign keys, and `CHECK` constraints (`balance_cents >= 0`, `amount_cents > 0`, `sender_id <> recipient_id`) (REQ-1, REQ-2).

## 3. Account Lifecycle & Atomic Transfers

- [x] 3.1 Implement `create_account(conn, account_id, initial_cents) -> AccountRecord` using parameterized `?` SQL inside `_atomic(conn)`, translating duplicate-key `sqlite3.IntegrityError` into a descriptive `ValueError` without modifying existing rows (REQ-5, REQ-6, REQ-7, REQ-8, REQ-20).
- [x] 3.2 Implement `get_account(conn, account_id) -> AccountRecord` using parameterized `?` SQL, raising a descriptive `ValueError` on empty/whitespace or missing `account_id` (REQ-9, REQ-10, REQ-20).
- [x] 3.3 Implement `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents) -> TransferReceipt` validating all inputs and rejecting self-transfers, then executing duplicate-`tx_id` check, sender/recipient existence checks, sufficient-funds check, guarded debit, credit, and transfer record insertion atomically via parameterized `?` SQL with exact integer arithmetic (REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17, REQ-18, REQ-19, REQ-20).

## 4. Unit Tests & Verification

- [x] 4.1 Create `tests/test_ledger_store.py` with an in-memory SQLite `pytest` fixture and tests for idempotent `init_ledger_schema` (preserving existing records) and Pydantic model validation (`extra="forbid"` rejection and exact `int` fields) (REQ-1, REQ-2, REQ-3, REQ-4).
- [x] 4.2 Add unit tests for `create_account` and `get_account` covering positive and zero initial balances, empty/whitespace IDs, negative/`float`/`bool` balances, duplicate `account_id`, and unknown account lookups (REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10).
- [x] 4.3 Add unit tests for `transfer_cents` covering valid single and chained transfers, strict cent conservation, zero/negative/`float`/`bool` amounts, empty/whitespace IDs, self-transfers, unknown sender/recipient, duplicate `tx_id`, and overdraft rejection with zero side effects (REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17, REQ-18).
- [x] 4.4 Add unit tests verifying mid-transfer atomic rollback (via a SQLite `BEFORE INSERT ON transfers` trigger raising `ABORT` in both standalone and active-transaction contexts) and SQL injection containment using SQL metacharacters in `account_id` and `tx_id` (REQ-19, REQ-20).
- [x] 4.5 Execute `pytest tests/test_ledger_store.py` and confirm all unit tests pass.
