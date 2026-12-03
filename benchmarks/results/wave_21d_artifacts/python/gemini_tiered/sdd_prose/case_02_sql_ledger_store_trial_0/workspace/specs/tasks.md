# Tasks: SQLite Ledger Store (`ledger_store`)

## Phase 1: Package Layout & Data Contracts

- [x] 1.1 Create `src/ledger_store/contracts.py` implementing `_require_exact_int`, `AccountRecord(BaseModel)`, and `TransferReceipt(BaseModel)` with `ConfigDict(extra="forbid")` and `mode="before"` field validators that reject `bool` and non-`int` cent values (`REQ-001`, `REQ-002`, `REQ-003`).
- [x] 1.2 Create `src/ledger_store/__init__.py` re-exporting `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` in `__all__`.

## Phase 2: Schema Initialization & Input Validation

- [x] 2.1 Create `src/ledger_store/repository.py` with private validation helpers `_validate_identifier(value: str, field_name: str) -> str` and `_validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int` raising descriptive `ValueError` exceptions for empty/whitespace identifiers, `bool`/`float`/non-`int` values, and out-of-range cent amounts (`REQ-003`, `REQ-007`, `REQ-008`, `REQ-013`, `REQ-014`).
- [x] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` enabling `PRAGMA foreign_keys = ON`, idempotently creating `accounts` and `transfers` tables with `CREATE TABLE IF NOT EXISTS`, `PRIMARY KEY`, `REFERENCES`, and `CHECK` constraints, and committing the transaction (`REQ-004`, `REQ-005`).

## Phase 3: Account Management Operations

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` in `src/ledger_store/repository.py` using pre-validation, `SAVEPOINT ledger_create_account`, parameterized `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)`, rollback and `ValueError` mapping on duplicate `sqlite3.IntegrityError`, and commit on success (`REQ-006`, `REQ-007`, `REQ-008`, `REQ-009`, `REQ-021`).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` in `src/ledger_store/repository.py` using identifier validation, parameterized `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?`, and raising `ValueError` when no row is found (`REQ-010`, `REQ-011`, `REQ-021`).

## Phase 4: Atomic Cent Transfers

- [x] 4.1 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` in `src/ledger_store/repository.py` with pre-transaction validation (non-empty `tx_id`/`sender_id`/`recipient_id`, distinct sender and recipient, positive exact integer `amount_cents`), `SAVEPOINT ledger_transfer`, parameterized sender/recipient lookups, overdraft check, parameterized `INSERT INTO transfers` (mapping duplicate `sqlite3.IntegrityError` to `ValueError`), guarded parameterized `UPDATE accounts` debit and credit, exact integer balance computation, full rollback on any exception, and commit (`REQ-012` through `REQ-021`).

## Phase 5: Unit Tests & Verification

- [x] 5.1 Create `tests/test_ledger_store.py` with an in-memory SQLite connection fixture (`sqlite3.connect(":memory:")`) and unit tests verifying `AccountRecord` and `TransferReceipt` reject unexpected extra fields with `pydantic.ValidationError` and reject `bool`/`float` cent values (`REQ-001`, `REQ-002`, `REQ-003`).
- [x] 5.2 Add unit tests in `tests/test_ledger_store.py` verifying `init_ledger_schema` succeeds idempotently across repeated calls while preserving existing `accounts` and `transfers` rows (`REQ-004`, `REQ-005`).
- [x] 5.3 Add unit tests in `tests/test_ledger_store.py` for `create_account` and `get_account` covering positive and zero initial balances, empty/whitespace `account_id`, negative/`bool`/`float` `initial_cents`, duplicate account creation leaving existing balance intact, and missing account retrieval (`REQ-006` through `REQ-011`).
- [x] 5.4 Add unit tests in `tests/test_ledger_store.py` for `transfer_cents` covering valid atomic transfers, total-cents conservation across multiple transfers, empty/whitespace `tx_id`, zero/negative/`bool`/`float` `amount_cents`, self-transfer, missing sender or recipient, duplicate `tx_id`, overdraft rejection with subsequent reuse of the unrecorded `tx_id`, and mid-transaction SQLite trigger failure rollback leaving zero partial mutations (`REQ-012` through `REQ-020`).
- [x] 5.5 Add SQL injection containment tests in `tests/test_ledger_store.py` verifying payloads such as `"a'); DROP TABLE accounts; --"` are stored and retrieved literally without executing injected SQL (`REQ-021`), and run `pytest` to verify all tests pass.