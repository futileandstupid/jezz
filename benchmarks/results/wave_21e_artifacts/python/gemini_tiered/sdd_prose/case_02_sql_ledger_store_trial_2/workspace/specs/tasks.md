# Implementation Tasks: `ledger_store` SQLite Ledger Package

## Phase 1: Package Structure & Domain Contracts
- [x] 1.1 Create `src/ledger_store/contracts.py` defining `AccountRecord` and `TransferReceipt` as `pydantic.BaseModel` classes with `model_config = ConfigDict(extra="forbid")` and exact `str`/`int` fields (REQ-017, REQ-019).
- [x] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` via `__all__`.

## Phase 2: Repository Validation, Transactions, & Schema Management
- [x] 2.1 Implement `_validate_identifier` and `_validate_cents` helpers in `src/ledger_store/repository.py` to reject empty/whitespace strings, `bool`, `float`, non-integers, and out-of-range values with descriptive `ValueError` exceptions (REQ-004, REQ-005, REQ-010, REQ-012, REQ-019).
- [x] 2.2 Implement `_atomic_transaction(conn: sqlite3.Connection)` context manager in `src/ledger_store/repository.py` using `BEGIN IMMEDIATE`/`COMMIT`/`ROLLBACK` (and `SAVEPOINT` when `conn.in_transaction` is true) so all failures roll back cleanly without swallowing exceptions (REQ-016).
- [x] 2.3 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` enabling `PRAGMA foreign_keys = ON` and idempotently creating `accounts` and `transfers` tables with `PRIMARY KEY`, `FOREIGN KEY`, and `CHECK` constraints (REQ-001, REQ-002).

## Phase 3: Account Lifecycle & Atomic Transfer Operations
- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized `?` SQL, raising `ValueError` on invalid inputs or duplicate `account_id` without mutating existing rows (REQ-003, REQ-004, REQ-005, REQ-006, REQ-018).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using parameterized `?` SQL, raising `ValueError` for empty/whitespace or unknown `account_id` (REQ-007, REQ-008, REQ-018).
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with pre-transaction validation (identifiers, exact integer `amount_cents > 0`, `sender_id != recipient_id`) and atomic execution inside `_atomic_transaction` (account existence checks, overdraft rejection, parameterized `transfers` insert with duplicate `tx_id` rejection, exact integer sender debit and recipient credit, and full rollback on any error) (REQ-009, REQ-010, REQ-011, REQ-012, REQ-013, REQ-014, REQ-015, REQ-016, REQ-018, REQ-019).

## Phase 4: Unit Tests & Verification
- [x] 4.1 Create `tests/test_ledger_store.py` with `pytest` fixtures for in-memory SQLite connections and tests verifying idempotent `init_ledger_schema` execution preserving existing rows (REQ-001, REQ-002).
- [x] 4.2 Add `pytest` unit tests in `tests/test_ledger_store.py` for `create_account` and `get_account` covering valid zero/positive balances, empty/whitespace IDs, negative/`bool`/`float` balances, duplicate `account_id`, and unknown account lookups (REQ-003, REQ-004, REQ-005, REQ-006, REQ-007, REQ-008).
- [x] 4.3 Add `pytest` unit tests in `tests/test_ledger_store.py` for `transfer_cents` covering valid atomic transfers, exact cent conservation, non-positive/`bool`/`float` amounts, self-transfers, empty/whitespace IDs, unknown sender/recipient, duplicate `tx_id`, overdraft rejection, and mid-transaction SQLite failure rollback (e.g., via a `BEFORE UPDATE` abort trigger) (REQ-009, REQ-010, REQ-011, REQ-012, REQ-013, REQ-014, REQ-015, REQ-016, REQ-019).
- [x] 4.4 Add `pytest` unit tests in `tests/test_ledger_store.py` verifying `pydantic.ValidationError` on unexpected fields for `AccountRecord` and `TransferReceipt` and verifying SQL injection payloads are safely contained by parameterized `?` queries (REQ-017, REQ-018).
- [x] 4.5 Run `pytest` to confirm all tests pass and update all completed items in `tasks.md` from `- [ ]` to `- [x]`.
