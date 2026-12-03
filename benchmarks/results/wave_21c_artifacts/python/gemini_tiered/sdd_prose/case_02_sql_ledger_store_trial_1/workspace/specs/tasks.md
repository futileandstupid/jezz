# Tasks: SQLite Ledger Store (`ledger_store`)

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/ledger_store/contracts.py` defining strict Pydantic v2 models `AccountRecord(account_id: str, balance_cents: int)` and `TransferReceipt(tx_id: str, sender_balance_cents: int, recipient_balance_cents: int, amount_cents: int)` with `ConfigDict(extra="forbid", strict=True)`, non-blank identifier validation, `balance_cents >= 0`, `sender_balance_cents >= 0`, `recipient_balance_cents >= 0`, and `amount_cents > 0` (REQ-18, REQ-19).
- [x] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents`.

## Phase 2: SQLite Repository Implementation

- [x] 2.1 Implement private input validation helpers `_validate_identifier(value: str, field_name: str) -> str` and `_validate_exact_cents(value: int, field_name: str, *, min_value: int) -> int` in `src/ledger_store/repository.py` to reject empty/whitespace strings, `bool`, `float`, non-`int` values, and out-of-bounds cent amounts with descriptive `ValueError` exceptions (REQ-04, REQ-05, REQ-10, REQ-11, REQ-18).
- [x] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` using `CREATE TABLE IF NOT EXISTS` for `accounts` (`account_id TEXT PRIMARY KEY`, `balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)`) and `transfers` (`tx_id TEXT PRIMARY KEY`, `sender_id TEXT NOT NULL`, `recipient_id TEXT NOT NULL`, `amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)`, foreign keys to `accounts`), committing on success and rolling back on failure (REQ-01, REQ-02).
- [x] 2.3 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` in `src/ledger_store/repository.py` using parameterized `?` SQL, committing on success, rolling back and raising descriptive `ValueError` on duplicate `account_id` (`sqlite3.IntegrityError`) or invalid inputs (REQ-03, REQ-04, REQ-05, REQ-06, REQ-17).
- [x] 2.4 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` in `src/ledger_store/repository.py` using parameterized `?` SQL and raising a descriptive `ValueError` for empty or unknown `account_id` (REQ-07, REQ-08, REQ-17).
- [x] 2.5 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` in `src/ledger_store/repository.py` with upfront validation (non-blank `tx_id`, distinct `sender_id`/`recipient_id`, exact `int` `amount_cents > 0`), single-transaction parameterized `?` SQL for account lookup, overdraft check, `transfers` insert, guarded sender debit, and recipient credit, exact integer balance arithmetic, and full `conn.rollback()` on any validation or database error (REQ-09, REQ-10, REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17, REQ-18).

## Phase 3: Unit & Integration Tests (`tests/test_ledger_store.py`)

- [x] 3.1 Add `pytest` fixtures and tests in `tests/test_ledger_store.py` verifying idempotent `init_ledger_schema(conn)` execution (double invocation preserves existing rows and both tables exist) (REQ-01, REQ-02).
- [x] 3.2 Add tests in `tests/test_ledger_store.py` covering `create_account` and `get_account` for positive and `0` cent balances, empty/whitespace `account_id`, negative/`float`/`bool` `initial_cents`, duplicate `account_id`, and unknown/empty `get_account` lookups (REQ-03..REQ-08).
- [x] 3.3 Add tests in `tests/test_ledger_store.py` covering `transfer_cents` normal flow, cent conservation across accounts, full-balance transfer down to `0`, and rejection without DB mutation for empty/whitespace `tx_id`, `amount_cents <= 0`, `float`/`bool` amounts, self-transfers, unknown sender/recipient, duplicate `tx_id`, and overdrafts (REQ-09..REQ-15, REQ-18).
- [x] 3.4 Add an atomicity rollback test in `tests/test_ledger_store.py` simulating a mid-transfer SQLite error (e.g., via a `BEFORE UPDATE` trigger raising `ABORT` on recipient credit) to verify neither sender debit nor `transfers` row persists (REQ-16).
- [x] 3.5 Add security and contract validation tests in `tests/test_ledger_store.py` verifying SQL injection payloads in `account_id` are stored/queried literally without affecting other accounts, and verifying `AccountRecord` and `TransferReceipt` reject unexpected extra fields, `float`, and `bool` cent values with `pydantic.ValidationError` (REQ-17, REQ-19).

## Phase 4: Verification

- [x] 4.1 Run `pytest` against `tests/test_ledger_store.py` and verify all tests pass with zero warnings or skipped cases.
- [x] 4.2 Review all modules against the Engineering Constitution (Python 3.14 type annotations, exact integer arithmetic, `?` SQL placeholders only, no swallowed exceptions) and mark all completed items in `tasks.md`.