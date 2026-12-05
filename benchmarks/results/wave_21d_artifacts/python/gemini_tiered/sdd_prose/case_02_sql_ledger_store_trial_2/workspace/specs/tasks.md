# Tasks: SQLite Ledger Store (`ledger_store`)

Ordered implementation and unit-testing checklist derived from `spec.md` and `design.md`.

## Phase 1: Package Structure & Data Contracts

- [ ] 1.1 Create `src/ledger_store/contracts.py` defining `AccountRecord` (`account_id: str`, `balance_cents: int`) and `TransferReceipt` (`tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, `amount_cents: int`) with `model_config = ConfigDict(extra="forbid", strict=True)` and field bounds (`min_length=1`, `ge=0`, `gt=0`).
- [ ] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` via `__all__`.

## Phase 2: Repository Helpers & Schema Initialization

- [ ] 2.1 Implement `_validate_identifier(value: str, field_name: str) -> str` and `_validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int` in `src/ledger_store/repository.py`, rejecting empty/whitespace strings, `bool`, `float`/non-`int` values, and out-of-range cent values with descriptive `ValueError` exceptions.
- [ ] 2.2 Implement `_atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]` context manager in `src/ledger_store/repository.py` using `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` (and `SAVEPOINT` / `RELEASE SAVEPOINT` / `ROLLBACK TO SAVEPOINT` when `conn.in_transaction` is already `True`) to guarantee zero partial mutations on any exception.
- [ ] 2.3 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` enabling `PRAGMA foreign_keys = ON` and idempotently creating the `accounts` and `transfers` tables (`CREATE TABLE IF NOT EXISTS`) with primary keys, `INTEGER` cent columns, foreign keys, and `CHECK` constraints (`REQ-1`).

## Phase 3: Account Management Operations

- [ ] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` in `src/ledger_store/repository.py` using `_validate_identifier`, `_validate_cents(..., allow_zero=True)`, `_atomic_transaction(conn)`, parameterized `INSERT` (`?`), and translating `sqlite3.IntegrityError` into `ValueError` for duplicate `account_id` (`REQ-2`, `REQ-3`, `REQ-4`, `REQ-5`, `REQ-6`, `REQ-7`).
- [ ] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` in `src/ledger_store/repository.py` using `_validate_identifier`, parameterized `SELECT` (`?`), raising `ValueError` when no row is found, and returning `AccountRecord` (`REQ-2`, `REQ-8`, `REQ-9`).

## Phase 4: Atomic Transfer Operations

- [ ] 4.1 Implement fail-fast input validation in `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` in `src/ledger_store/repository.py`, rejecting empty/whitespace identifiers, `sender_id == recipient_id`, and non-positive or non-`int`/`bool` `amount_cents` with `ValueError` before opening a transaction (`REQ-12`, `REQ-13`, `REQ-14`).
- [ ] 4.2 Implement the atomic transfer body inside `_atomic_transaction(conn)` in `transfer_cents`: query sender and recipient via parameterized SQL, raise `ValueError` if either is missing or if `amount_cents > sender_balance`, insert the transfer row (translating duplicate `tx_id` `sqlite3.IntegrityError` into `ValueError`), compute exact integer post-transfer balances conserving total cents, update both accounts via parameterized `UPDATE`, and return `TransferReceipt` (`REQ-2`, `REQ-3`, `REQ-10`, `REQ-11`, `REQ-15`, `REQ-16`, `REQ-17`, `REQ-18`).

## Phase 5: Unit Testing & Verification

- [ ] 5.1 Create `tests/test_ledger_store.py` with `pytest` fixtures for initialized in-memory SQLite connections and add tests verifying idempotent `init_ledger_schema(conn)` calls create required tables and preserve existing rows (`REQ-1`).
- [ ] 5.2 Add unit tests in `tests/test_ledger_store.py` verifying `AccountRecord` and `TransferReceipt` reject extra fields, `float` values, `bool` values, negative balances, and non-positive transfer amounts (`REQ-3`, Article IV).
- [ ] 5.3 Add unit tests in `tests/test_ledger_store.py` for `create_account` and `get_account` covering positive and zero initial balances, empty/whitespace `account_id`, negative/`float`/`bool` `initial_cents`, duplicate `account_id` leaving original balance intact, and unknown/empty `get_account` lookups (`REQ-4` through `REQ-9`).
- [ ] 5.4 Add unit tests in `tests/test_ledger_store.py` for `transfer_cents` covering valid transfers, exact cent conservation, non-positive/`float`/`bool` amounts, empty/whitespace identifiers, self-transfers, unknown sender or recipient, duplicate `tx_id`, and overdrafts with zero database mutations (`REQ-10` through `REQ-17`).
- [ ] 5.5 Add atomicity rollback test in `tests/test_ledger_store.py` simulating a mid-transfer SQLite failure (e.g., `BEFORE UPDATE` trigger raising `ABORT` on recipient credit) verifying full rollback of both `transfers` and sender balance (`REQ-18`), plus SQL injection safety tests passing metacharacter payloads such as `"alice'; DROP TABLE accounts; --"` (`REQ-2`).
- [ ] 5.6 Run `pytest` to verify all tests pass with zero errors, confirm exact signature and constitution compliance across `src/ledger_store/` and `tests/test_ledger_store.py`, and update all completed items in `tasks.md` to `- [x]`.
