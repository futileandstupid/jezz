# Implementation Tasks: `ledger_store` SQLite Ledger Package

## Phase 1: Package Scaffolding & Data Contracts

- [x] 1.1 Create `src/ledger_store/contracts.py` defining `AccountRecord` (`account_id: str`, `balance_cents: int`) and `TransferReceipt` (`tx_id: str`, `sender_balance_cents: int`, `recipient_balance_cents: int`, `amount_cents: int`) as `pydantic.BaseModel` subclasses with `model_config = ConfigDict(extra="forbid")` (REQ-018).
- [x] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` in `__all__`.

## Phase 2: Validation Helpers, Transaction Control & Schema Initialization

- [x] 2.1 Implement `_validate_identifier(value: str, field_name: str) -> str` and `_validate_exact_int(value: int, field_name: str) -> int` (explicitly rejecting `bool`, `float`, and non-`int` values) in `src/ledger_store/repository.py` (REQ-004, REQ-005, REQ-010, REQ-012, REQ-019).
- [x] 2.2 Implement `_atomic_savepoint(conn: sqlite3.Connection, name: str) -> Iterator[None]` context manager in `src/ledger_store/repository.py` using `SAVEPOINT`, `ROLLBACK TO SAVEPOINT`, and `RELEASE SAVEPOINT` to guarantee atomic rollback on any failure (REQ-016).
- [x] 2.3 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` enabling `PRAGMA foreign_keys = ON` and idempotently creating `accounts` and `transfers` tables with `PRIMARY KEY`, `NOT NULL`, `FOREIGN KEY`, and `CHECK` constraints (REQ-001, REQ-002).

## Phase 3: Account & Atomic Transfer Repository Operations

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` in `src/ledger_store/repository.py` with input validation, parameterized `INSERT` (`?`), atomic savepoint, and `sqlite3.IntegrityError` translation to `ValueError` (REQ-003, REQ-004, REQ-005, REQ-006, REQ-017).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` in `src/ledger_store/repository.py` with identifier validation, parameterized `SELECT` (`?`), and `ValueError` on unknown accounts (REQ-007, REQ-008, REQ-017).
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` in `src/ledger_store/repository.py` with pre-transaction validation (non-empty IDs, distinct sender/recipient, exact positive `int` amount), atomic savepoint, duplicate `tx_id` check, sender/recipient existence checks, sufficient-funds check, exact integer debit/credit updates, parameterized `transfers` insert, and full rollback on error (REQ-009, REQ-010, REQ-011, REQ-012, REQ-013, REQ-014, REQ-015, REQ-016, REQ-017, REQ-019).

## Phase 4: Unit Testing & Verification

- [x] 4.1 Create `tests/test_ledger_store.py` with in-memory SQLite fixtures and unit tests verifying idempotent `init_ledger_schema` execution and preservation of existing data (REQ-001, REQ-002).
- [x] 4.2 Add unit tests in `tests/test_ledger_store.py` for `create_account` and `get_account` covering positive and zero initial balances, unknown account lookup, duplicate `account_id`, empty/whitespace `account_id`, negative `initial_cents`, and `bool`/`float` rejection (REQ-003, REQ-004, REQ-005, REQ-006, REQ-007, REQ-008).
- [x] 4.3 Add unit tests in `tests/test_ledger_store.py` for `transfer_cents` covering valid atomic transfers conserving total cents, non-positive/`bool`/`float` amounts, self-transfer, empty identifiers, missing sender or recipient, duplicate `tx_id`, overdraft rejection, and mid-transaction SQLite failure rollback (REQ-009, REQ-010, REQ-011, REQ-012, REQ-013, REQ-014, REQ-015, REQ-016, REQ-019).
- [x] 4.4 Add security and contract validation unit tests in `tests/test_ledger_store.py` verifying SQL injection strings are handled strictly as literal identifiers and that `AccountRecord` and `TransferReceipt` raise `pydantic.ValidationError` on unexpected extra fields (REQ-017, REQ-018).
- [x] 4.5 Run `pytest` to verify all tests in `tests/test_ledger_store.py` pass and mark all completed checklist items in `tasks.md` as `- [x]`.
