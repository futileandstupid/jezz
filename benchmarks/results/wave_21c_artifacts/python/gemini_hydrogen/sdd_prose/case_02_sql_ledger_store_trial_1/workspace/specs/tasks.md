# tasks.md
# Implementation Tasks: SQLite Ledger Store (`ledger_store`)

## 1. Package Setup & Data Contracts

- [x] 1.1 Create package layout (`src/ledger_store/__init__.py`, `src/ledger_store/contracts.py`, `src/ledger_store/repository.py`, `tests/test_ledger_store.py`) and export public symbols in `src/ledger_store/__init__.py`.
- [x] 1.2 Implement `AccountRecord` and `TransferReceipt` in `src/ledger_store/contracts.py` as `pydantic.BaseModel` classes with `model_config = ConfigDict(extra="forbid")` and exact integer cent fields.

## 2. Repository Validation & Schema Initialization

- [x] 2.1 Implement private validation and query helpers in `src/ledger_store/repository.py`: `_validate_non_empty_id`, `_validate_exact_int` (rejecting `bool` and `float`), and `_fetch_balance` (using parameterized `?` SQL).
- [x] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` using `CREATE TABLE IF NOT EXISTS` for `accounts` (`account_id TEXT PRIMARY KEY`, `balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)`) and `ledger_transactions` (`tx_id TEXT PRIMARY KEY`, `sender_id`, `recipient_id`, `amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)`, foreign keys) (`REQ-01`, `REQ-02`).

## 3. Account & Transfer Repository Operations

- [x] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` with non-empty ID validation, `initial_cents >= 0` exact-int validation, parameterized `INSERT`, and `sqlite3.IntegrityError` translation to `ValueError` (`REQ-03`, `REQ-04`, `REQ-05`, `REQ-06`, `REQ-15`).
- [x] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` with non-empty ID validation, parameterized `SELECT`, and `ValueError` on missing accounts (`REQ-07`, `REQ-08`, `REQ-15`).
- [x] 3.3 Implement `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` with pre-transaction validation (non-empty IDs, distinct `sender_id != recipient_id`, exact-int `amount_cents >= 1`), atomic `with conn:` transaction, overdraft check, duplicate `tx_id` rejection via `sqlite3.IntegrityError` -> `ValueError`, exact integer balance updates, and `TransferReceipt` return (`REQ-09` through `REQ-15`).

## 4. Unit Tests & Verification

- [x] 4.1 Create `tests/test_ledger_store.py` with an in-memory `sqlite3.Connection` fixture initialized via `init_ledger_schema`, plus tests for idempotent schema initialization (`REQ-01`, `REQ-02`) and strict Pydantic contract validation (`extra="forbid"`).
- [x] 4.2 Add unit tests for `create_account` and `get_account` covering valid creation (including `initial_cents=0`), empty/whitespace IDs, negative or `bool`/`float` `initial_cents`, duplicate `account_id`, and unknown `account_id` (`REQ-03` through `REQ-08`, `REQ-15`).
- [x] 4.3 Add unit tests for `transfer_cents` covering valid atomic transfers with exact integer conservation, `amount_cents <= 0` or `bool`/`float`, self-transfers, empty `tx_id`, unknown sender/recipient, overdrafts, and duplicate `tx_id`, asserting zero partial mutations after every failure (`REQ-09` through `REQ-15`).
- [x] 4.4 Run `pytest` on `tests/test_ledger_store.py` and verify all tests pass with zero failures or skipped assertions.
