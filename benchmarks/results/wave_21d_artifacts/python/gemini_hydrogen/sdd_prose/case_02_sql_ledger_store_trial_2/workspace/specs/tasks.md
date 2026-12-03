# tasks.md
# Implementation Tasks: SQLite Ledger Store (`ledger_store`)

## 1. Package Setup & Data Contracts

- [ ] 1.1 Create `src/ledger_store/__init__.py` exporting the public API (`AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, `transfer_cents`).
- [ ] 1.2 Implement `AccountRecord` and `TransferReceipt` as immutable Pydantic v2 `BaseModel` classes (`ConfigDict(frozen=True, extra="forbid")`) with exact `int` cent fields in `src/ledger_store/contracts.py`.

## 2. Schema Initialization & Validation Helpers

- [ ] 2.1 Implement `_validate_identifier(value: str, field_name: str) -> str` and `_validate_exact_int(value: int, field_name: str) -> int` in `src/ledger_store/repository.py`, raising `ValueError` on empty/whitespace strings, `bool`, `float`, or non-integer values.
- [ ] 2.2 Implement `init_ledger_schema(conn: sqlite3.Connection) -> None` in `src/ledger_store/repository.py` using `CREATE TABLE IF NOT EXISTS` for `accounts` and `transfers` with `PRIMARY KEY`, `FOREIGN KEY`, and `CHECK` constraints.

## 3. Account Repository Operations

- [ ] 3.1 Implement `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord` in `src/ledger_store/repository.py` using parameterized `?` SQL, rejecting `initial_cents < 0` and duplicate `account_id` (`sqlite3.IntegrityError`) with `ValueError`.
- [ ] 3.2 Implement `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord` in `src/ledger_store/repository.py` using parameterized `?` SQL and raising `ValueError` when the account does not exist or `account_id` is invalid.

## 4. Atomic Cent Transfer

- [ ] 4.1 Implement pre-transaction validation in `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt` for `tx_id`, `sender_id`, `recipient_id`, `sender_id != recipient_id`, and exact integer `amount_cents > 0`.
- [ ] 4.2 Implement atomic transaction execution (`BEGIN IMMEDIATE` ... `COMMIT`) in `transfer_cents`: check duplicate `tx_id`, verify sender and recipient exist, enforce `sender_balance >= amount_cents`, update both balances with exact integer arithmetic, insert the `transfers` audit row using `?` placeholders, and return `TransferReceipt`.
- [ ] 4.3 Ensure `transfer_cents` rolls back the transaction (`conn.rollback()`) on any validation failure or unexpected `sqlite3.Error` / `Exception` so zero partial mutations persist, and propagates a descriptive error.

## 5. Unit Testing & Verification

- [ ] 5.1 Add `pytest` tests in `tests/test_ledger_store.py` verifying idempotent `init_ledger_schema` execution on `:memory:` and file-backed SQLite connections without losing existing data.
- [ ] 5.2 Add `pytest` tests in `tests/test_ledger_store.py` covering `create_account` and `get_account` normal flows (`0` and positive cents) and `ValueError` edge cases (empty/whitespace IDs, negative cents, `float`/`bool` inputs, duplicate IDs, unknown accounts) and `extra="forbid"` on `contracts` models.
- [ ] 5.3 Add `pytest` tests in `tests/test_ledger_store.py` covering `transfer_cents` normal flows (exact cent conservation, `TransferReceipt` values) and rejection cases (empty `tx_id`, `amount_cents <= 0`, `float`/`bool` `amount_cents`, self-transfer, missing sender/recipient, overdraft, duplicate `tx_id`) with zero partial mutations.
- [ ] 5.4 Add a `pytest` test in `tests/test_ledger_store.py` simulating an unexpected mid-transfer SQLite failure (e.g., via a SQLite trigger after debit) and verifying full rollback and descriptive error propagation.
- [ ] 5.5 Run `pytest` on `tests/test_ledger_store.py` and confirm all tests pass.
