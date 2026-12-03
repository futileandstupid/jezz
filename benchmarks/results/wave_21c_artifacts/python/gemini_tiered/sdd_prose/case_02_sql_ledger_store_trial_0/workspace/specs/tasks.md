# Implementation Tasks: SQLite Ledger Store (`ledger_store`)

## Phase 1: Data Contracts & Package Scaffolding

- [x] 1.1 Create `src/ledger_store/contracts.py` defining `AccountRecord(account_id: str, balance_cents: int)` and `TransferReceipt(tx_id: str, sender_balance_cents: int, recipient_balance_cents: int, amount_cents: int)` as `pydantic.BaseModel` subclasses with `model_config = ConfigDict(extra="forbid", strict=True)` and domain `Field` constraints (`min_length=1`, `ge=0`, `gt=0`) (REQ-19, Article II, Article IV).
- [x] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` with an explicit `__all__` list.

## Phase 2: Repository Helpers & Schema Management (`src/ledger_store/repository.py`)

- [x] 2.1 Implement internal validation helpers `_validate_non_empty_id(value: object, field_name: str) -> str` and `_validate_exact_int(value: object, field_name: str, *, min_value: int) -> int` with explicit Python 3.14 type annotations, rejecting empty/whitespace strings, non-strings, `bool`, `float`, and out-of-range values with descriptive `ValueError` exceptions (REQ-04, REQ-05, REQ-10, REQ-12, REQ-18, REQ-19).
- [x] 2.2 Implement `_atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]` using `contextlib.contextmanager` to manage `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` for standalone connections and `SAVEPOINT ledger_op` / `RELEASE SAVEPOINT` / `ROLLBACK TO SAVEPOINT` for nested transactions without swallowing exceptions (REQ-16, Article V).
- [x] 2.3 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` to enable `PRAGMA foreign_keys = ON` (when `not conn.in_transaction`) and idempotently create the `accounts` and `transfers` tables using `CREATE TABLE IF NOT EXISTS` with `PRIMARY KEY`, `FOREIGN KEY`, and `CHECK` constraints (REQ-01, REQ-02).

## Phase 3: Account & Transfer Operations (`src/ledger_store/repository.py`)

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` with input validation, parameterized `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)`, duplicate `account_id` translation from `sqlite3.IntegrityError` to `ValueError`, and clean rollback on failure (REQ-03, REQ-04, REQ-05, REQ-06, REQ-17).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` with input validation, parameterized `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?`, and `ValueError` on missing accounts (REQ-07, REQ-08, REQ-17).
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with fail-fast validation (non-empty IDs, exact integer `amount_cents > 0`, `sender_id != recipient_id`), atomic deduplication check on `tx_id`, sender/recipient existence and overdraft checks, exact integer balance arithmetic, parameterized `UPDATE` and `INSERT` statements, and full rollback on any error (REQ-09 through REQ-18).

## Phase 4: Unit Testing & Verification (`tests/test_ledger_store.py`)

- [x] 4.1 Author pytest tests verifying Pydantic contract strictness on `AccountRecord` and `TransferReceipt` (rejecting extra fields, `float`/`bool` coercion, empty IDs, and invalid numeric bounds) (Article II, Article IV).
- [x] 4.2 Author pytest tests for `init_ledger_schema` verifying idempotent repeated calls preserve existing account and transfer rows (REQ-01, REQ-02).
- [x] 4.3 Author pytest tests for `create_account` and `get_account` covering zero and positive integer balances, retrieval accuracy, and `ValueError` rejections for empty/whitespace IDs, negative/`bool`/`float` balances, duplicate `account_id`, and unknown `account_id` (REQ-03 through REQ-08).
- [x] 4.4 Author pytest tests for `transfer_cents` normal flows: standard transfer, full-balance drain (`sender_balance_cents == 0`), and strict integer cent conservation across multi-hop transfers (REQ-09, REQ-18).
- [x] 4.5 Author pytest tests for `transfer_cents` rejection flows: non-positive/`bool`/`float` amounts, empty/whitespace IDs, self-transfer, unknown sender or recipient, duplicate `tx_id`, and overdraft by 1 cent, asserting zero partial mutations to accounts or transfers (REQ-10 through REQ-15).
- [x] 4.6 Author pytest tests for mid-transfer failure atomicity (using a SQLite `BEFORE INSERT ON transfers` trigger with `RAISE(ABORT, ...)` to confirm full rollback and error propagation) and SQL injection resistance using payloads such as `"bob'; DROP TABLE accounts; --"` (REQ-16, REQ-17).
- [x] 4.7 Execute `pytest` on `tests/test_ledger_store.py`, confirm all tests pass, and mark all checklist items in `tasks.md` complete (Article VII).
