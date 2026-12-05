# Implementation Tasks: `ledger_store` SQLite Ledger Package

## Phase 1: Package Structure & Data Contracts

- [ ] 1.1 Create `src/ledger_store/contracts.py` defining `AccountRecord` (`account_id: str`, `balance_cents: int`) and `TransferReceipt` (`tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, `amount_cents: int`) as `pydantic.BaseModel` subclasses with `model_config = ConfigDict(extra="forbid")` (REQ-001, REQ-002).
- [ ] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` via `__all__`.

## Phase 2: Repository Validation & Schema Initialization

- [ ] 2.1 Implement private input validation helpers in `src/ledger_store/repository.py`: `_validate_non_empty_id(value: str, field_name: str) -> str` (rejecting non-strings and empty/whitespace-only strings with `ValueError`) and `_validate_exact_int(value: int, field_name: str, *, min_value: int) -> int` (rejecting `bool`, `float`, non-`int` types, and values below `min_value` with `ValueError`).
- [ ] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` to enable `PRAGMA foreign_keys = ON` and idempotently create the `accounts` (`account_id TEXT PRIMARY KEY`, `balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)`) and `transfers` (`tx_id TEXT PRIMARY KEY`, `sender_id TEXT NOT NULL`, `recipient_id TEXT NOT NULL`, `amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)`, `CHECK (sender_id != recipient_id)`, foreign keys to `accounts`) tables using `CREATE TABLE IF NOT EXISTS` (REQ-003, REQ-004).

## Phase 3: Account & Atomic Transfer Operations

- [ ] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` using parameterized SQL (`?`), validating inputs, converting `sqlite3.IntegrityError` on duplicate `account_id` into a descriptive `ValueError` with rollback, and returning `AccountRecord` (REQ-005, REQ-006, REQ-007, REQ-008, REQ-019).
- [ ] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` using parameterized SQL (`?`), validating `account_id`, raising `ValueError` when the account does not exist, and returning `AccountRecord` (REQ-009, REQ-010, REQ-019).
- [ ] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with full pre-validation (non-empty IDs, exact integer `amount_cents >= 1`, distinct sender and recipient) and an atomic transaction that verifies both accounts exist, checks sufficient sender balance, computes exact integer post-transfer balances conserving total cents, inserts the `transfers` row (converting duplicate `tx_id` `sqlite3.IntegrityError` into `ValueError`), updates both `accounts` rows via parameterized `?` queries, commits on success, rolls back on any error without partial mutations, and returns `TransferReceipt` (REQ-011 through REQ-019).

## Phase 4: Unit Testing & Verification

- [ ] 4.1 Create `tests/test_ledger_store.py` with tests verifying `AccountRecord` and `TransferReceipt` field types and `extra="forbid"` rejection of unexpected fields (REQ-001, REQ-002).
- [ ] 4.2 Add unit tests in `tests/test_ledger_store.py` for `init_ledger_schema` verifying table creation and idempotent repeated invocation without erasing existing rows (REQ-003, REQ-004).
- [ ] 4.3 Add unit tests in `tests/test_ledger_store.py` for `create_account` and `get_account` covering valid positive and zero balances, empty/whitespace `account_id`, negative/`float`/`bool` `initial_cents`, duplicate `account_id`, unknown `account_id` lookup, and SQL injection payload safety (e.g., `"a' OR '1'='1"`) (REQ-005 through REQ-010, REQ-019).
- [ ] 4.4 Add unit tests in `tests/test_ledger_store.py` for `transfer_cents` covering valid atomic transfers with strict cent conservation, non-positive/`float`/`bool` amounts, empty/whitespace IDs, self-transfers, unknown sender/recipient, overdraft rollback with zero partial mutation, and duplicate `tx_id` rollback with zero partial mutation (REQ-011 through REQ-019).
- [ ] 4.5 Run `pytest` to verify the full test suite passes cleanly and mark all completed checklist items in `tasks.md` as `- [x]`.
