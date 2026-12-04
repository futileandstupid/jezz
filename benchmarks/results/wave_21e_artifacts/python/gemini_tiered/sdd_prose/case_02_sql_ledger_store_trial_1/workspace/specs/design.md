# Design Document: `ledger_store` SQLite Ledger Package

## 1. Architecture & Module Layout

The `ledger_store` package is structured into two focused runtime modules with clear separation of concerns (data contracts vs. persistence and transactional logic) and one comprehensive test module:

```text
src/
  ledger_store/
    __init__.py          # Package exports for public contracts and repository functions
    contracts.py         # Pydantic v2 data models (AccountRecord, TransferReceipt)
    repository.py        # SQLite DDL, input validation, atomic account & transfer operations
tests/
  test_ledger_store.py   # pytest unit test suite covering all REQ-1..REQ-20 & edge cases
```

### Design Principles
- **Specification Primacy**: Exact package paths, class names, field names, and function signatures from `spec.md` are preserved.
- **Type Safety**: Python 3.14 type annotations on all public and helper functions; strict Pydantic v2 models with `ConfigDict(extra="forbid")`.
- **Exact Integer Arithmetic**: All monetary balances and transfer amounts are represented exclusively as Python `int` cents and SQLite `INTEGER` columns; `float` and `bool` values are explicitly rejected.
- **Security & Containment**: Every SQL statement uses parameterized `?` placeholders; user-supplied identifiers are never interpolated into SQL strings.
- **Atomic Fault Handling**: Multi-step mutations run inside an explicit transaction/savepoint boundary that rolls back completely on any failure.

---

## 2. Public Types & Function Signatures

### `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

- Both models reject unexpected extra keys via `ConfigDict(extra="forbid")` (REQ-4).
- All monetary fields (`balance_cents`, `sender_balance_cents`, `recipient_balance_cents`, `amount_cents`) are typed strictly as `int` (REQ-3).

### `src/ledger_store/repository.py`

```python
import sqlite3
from ledger_store.contracts import AccountRecord, TransferReceipt


def init_ledger_schema(conn: sqlite3.Connection) -> None: ...


def create_account(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cents: int,
) -> AccountRecord: ...


def get_account(
    conn: sqlite3.Connection,
    account_id: str,
) -> AccountRecord: ...


def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt: ...
```

### `src/ledger_store/__init__.py`

Re-exports `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` in `__all__` for ergonomic imports while keeping `ledger_store.contracts` and `ledger_store.repository` as the canonical module paths.

---

## 3. SQLite Schema Design

`init_ledger_schema(conn)` executes the following idempotent DDL statements:

```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY,
    sender_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    CHECK (sender_id <> recipient_id),
    FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
);
```

### Schema Invariants
1. **Idempotency (REQ-1, REQ-2)**: `CREATE TABLE IF NOT EXISTS` ensures repeated calls to `init_ledger_schema(conn)` succeed without altering or deleting existing rows.
2. **Primary Keys**: `accounts.account_id` and `transfers.tx_id` enforce uniqueness at the database layer.
3. **Check Constraints**:
   - `balance_cents >= 0` prevents negative account balances at the storage layer.
   - `amount_cents > 0` prevents zero or negative transfer records.
   - `sender_id <> recipient_id` prevents self-transfer records.
4. **Foreign Keys**: `PRAGMA foreign_keys = ON` may be enabled during `init_ledger_schema(conn)` so referential integrity is enforced in SQLite alongside application-level checks.

---

## 4. Internal Helpers & Transaction Management

To keep `repository.py` cohesive and avoid duplicated validation or rollback boilerplate, three small internal helpers are defined:

### 4.1 `_validate_identifier(value: str, field_name: str) -> str`
- Checks `isinstance(value, str)` and `value.strip() != ""`.
- If invalid, raises `ValueError(f"{field_name} must be a non-empty string")`.
- Returns `value` unmodified (preserving exact literal identifiers, including punctuation or SQL metacharacters, for REQ-20).

### 4.2 `_validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int`
- Explicitly rejects booleans and non-integers: `if isinstance(value, bool) or not isinstance(value, int): raise ValueError(f"{field_name} must be an integer")`.
- If `allow_zero` is `True` (used by `create_account`), rejects `value < 0` with `ValueError(f"{field_name} must be non-negative")`.
- If `allow_zero` is `False` (used by `transfer_cents`), rejects `value <= 0` with `ValueError(f"{field_name} must be positive")`.
- Returns `value`.

### 4.3 `_atomic(conn: sqlite3.Connection) -> Iterator[None]`
A `@contextlib.contextmanager` providing atomic commit/rollback semantics that works reliably whether or not the caller already has an active transaction on `conn`:

- **Case A (`conn.in_transaction` is `False`)**:
  - Uses `with conn:` (SQLite's transactional context manager) which commits on normal exit and rolls back on any exception.
- **Case B (`conn.in_transaction` is `True`)**:
  - Issues `SAVEPOINT ledger_tx` before yielding.
  - On normal exit: issues `RELEASE SAVEPOINT ledger_tx`.
  - On any exception: issues `ROLLBACK TO SAVEPOINT ledger_tx` followed by `RELEASE SAVEPOINT ledger_tx`, then re-raises the exception.

This guarantees REQ-19 (zero partial mutations on mid-transfer errors) in both standalone and caller-managed transaction scenarios.

---

## 5. Function Algorithms

### 5.1 `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Execute `PRAGMA foreign_keys = ON`.
2. Inside `_atomic(conn)`, execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)`.
3. Return `None`.

### 5.2 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id = _validate_identifier(account_id, "account_id")` (REQ-6).
2. Validate `initial_cents = _validate_cents(initial_cents, "initial_cents", allow_zero=True)` (REQ-7).
3. Inside `_atomic(conn)`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)` (REQ-5, REQ-20).
   - Catch `sqlite3.IntegrityError as exc` and raise `ValueError(f"Account '{account_id}' already exists") from exc` (REQ-8).
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 5.3 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id = _validate_identifier(account_id, "account_id")` (REQ-10).
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)` (REQ-9, REQ-20).
3. Fetch one row. If `row is None`, raise `ValueError(f"Account '{account_id}' not found")` (REQ-10).
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

### 5.4 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. Validate inputs before touching the database:
   - `tx_id = _validate_identifier(tx_id, "tx_id")` (REQ-13)
   - `sender_id = _validate_identifier(sender_id, "sender_id")` (REQ-13)
   - `recipient_id = _validate_identifier(recipient_id, "recipient_id")` (REQ-13)
   - `amount_cents = _validate_cents(amount_cents, "amount_cents", allow_zero=False)` (REQ-14)
   - If `sender_id == recipient_id`, raise `ValueError("sender_id and recipient_id must be distinct")` (REQ-15).
2. Execute all reads and writes inside `_atomic(conn)` (REQ-11, REQ-19):
   - **Check duplicate `tx_id`**:
     - `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`.
     - If a row exists, raise `ValueError(f"Transfer '{tx_id}' already exists")` (REQ-17).
   - **Fetch sender balance**:
     - `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(sender_id,)`.
     - If `None`, raise `ValueError(f"Sender account '{sender_id}' not found")` (REQ-16).
   - **Fetch recipient balance**:
     - `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(recipient_id,)`.
     - If `None`, raise `ValueError(f"Recipient account '{recipient_id}' not found")` (REQ-16).
   - **Check sufficient funds**:
     - `sender_balance: int = sender_row[0]`
     - `recipient_balance: int = recipient_row[0]`
     - If `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds in account '{sender_id}': balance {sender_balance} < {amount_cents}")` (REQ-18).
   - **Compute exact integer post-transfer balances**:
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
   - **Debit sender (guarded update)**:
     - `UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ? AND balance_cents >= ?` with `(amount_cents, sender_id, amount_cents)`.
     - If `cursor.rowcount != 1`, raise `ValueError(f"Failed to debit account '{sender_id}'")`.
   - **Credit recipient**:
     - `UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?` with `(amount_cents, recipient_id)`.
     - If `cursor.rowcount != 1`, raise `ValueError(f"Failed to credit account '{recipient_id}'")`.
   - **Record transfer**:
     - `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     - Catch `sqlite3.IntegrityError as exc` -> rollback via `_atomic` and raise `ValueError(f"Transfer '{tx_id}' violated ledger integrity constraints") from exc`.
3. Return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.

Because both updates use exact integer addition/subtraction of the same `amount_cents`, `new_sender_balance + new_recipient_balance == sender_balance + recipient_balance` holds strictly (REQ-12).

---

## 6. Error-Handling & Security Matrix

| Condition | Requirement | Exception | Database Side Effects |
| --- | --- | --- | --- |
| Extra fields on `AccountRecord` / `TransferReceipt` | REQ-4 | `pydantic.ValidationError` | None |
| Empty/whitespace `account_id` in `create_account` / `get_account` | REQ-6, REQ-10 | `ValueError` | None |
| Negative, `float`, or `bool` `initial_cents` | REQ-3, REQ-7 | `ValueError` | None |
| Duplicate `account_id` in `create_account` | REQ-8 | `ValueError` | Rolled back; existing row untouched |
| Unknown `account_id` in `get_account` | REQ-10 | `ValueError` | None |
| Empty/whitespace `tx_id`, `sender_id`, or `recipient_id` | REQ-13 | `ValueError` | None |
| `amount_cents <= 0`, `float`, or `bool` in `transfer_cents` | REQ-3, REQ-14 | `ValueError` | None |
| `sender_id == recipient_id` | REQ-15 | `ValueError` | None |
| Unknown `sender_id` or `recipient_id` | REQ-16 | `ValueError` | None |
| Duplicate `tx_id` | REQ-17 | `ValueError` | None |
| `amount_cents > sender.balance_cents` | REQ-18 | `ValueError` | None |
| Mid-transfer SQLite error (e.g., trigger/constraint failure) | REQ-19 | `ValueError` / `sqlite3.Error` | Full rollback; zero partial mutations |
| SQL metacharacters in IDs (e.g., `"alice'; DROP TABLE accounts; --"`) | REQ-20 | None (handled safely as literal) | Stored/queried literally via `?` placeholders |

---

## 7. Verification Strategy (`tests/test_ledger_store.py`)

Unit tests will use fresh `sqlite3.connect(":memory:")` connections via a `pytest` fixture and verify:
1. **Schema Idempotency**: Calling `init_ledger_schema(conn)` repeatedly preserves existing rows.
2. **Contract Validation**: `AccountRecord` and `TransferReceipt` reject extra keys (`ValidationError`) and store exact `int` values.
3. **Account Lifecycle**: Creating accounts with positive and `0` balances, retrieving accounts, and rejecting empty/whitespace IDs, negative/float/bool balances, duplicate IDs, and missing IDs.
4. **Atomic Transfers & Conservation**: Valid transfers update both balances, return accurate `TransferReceipt`, and conserve total cents across single and chained transfers.
5. **Transfer Failure Modes**: Rejecting non-positive/float/bool amounts, self-transfers, unknown sender/recipient, duplicate `tx_id`, and overdrafts without mutating balances or inserting transfer rows.
6. **Mid-Transfer Rollback**: Installing a SQLite `BEFORE INSERT ON transfers` trigger that calls `RAISE(ABORT, 'injected failure')` to verify that after debiting sender and crediting recipient, a failure during transfer insertion rolls back both account updates completely.
7. **SQL Injection Containment**: Using malicious SQL strings as `account_id` and `tx_id` in `create_account`, `get_account`, and `transfer_cents` and verifying the `accounts` and `transfers` tables remain intact.
