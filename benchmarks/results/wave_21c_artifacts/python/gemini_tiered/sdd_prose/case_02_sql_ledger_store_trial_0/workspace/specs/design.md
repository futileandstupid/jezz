# Design Document: SQLite Ledger Store (`ledger_store`)

## 1. Architecture Overview

The `ledger_store` package implements an ACID-compliant, SQLite-backed monetary ledger targeting Python 3.14. All monetary values are represented and manipulated exclusively as exact integer cents (`int` in Python, `INTEGER` in SQLite). The architecture separates data validation contracts from SQLite persistence and transaction management into two cohesive modules, exposed through a clean package entrypoint.

### Package Layout

```
src/
  ledger_store/
    __init__.py      # Public API re-exports (__all__)
    contracts.py     # Strict Pydantic v2 data models (AccountRecord, TransferReceipt)
    repository.py    # Schema DDL, input validation helpers, atomic SQLite operations
tests/
  test_ledger_store.py  # Comprehensive pytest unit & edge-case suite
```

### Design Principles

1. **Specification Primacy**: Exact package paths, model names, field names, and repository function signatures match `spec.md`.
2. **Strict Type & Field Validation**: Pydantic models use `ConfigDict(extra="forbid", strict=True)` so unexpected JSON/dict fields and implicit `float`/`bool` coercions are rejected.
3. **Exact Integer Arithmetic**: Every balance mutation and conservation check uses Python `int` and SQLite `INTEGER`—never `float`.
4. **Parameterized SQL Only**: Every dynamic SQL statement uses `?` placeholders; string formatting or concatenation of runtime values into SQL is prohibited.
5. **Atomicity & Rollback Safety**: Multi-statement transfers execute inside an explicit transaction/savepoint guard that rolls back completely on any failure and re-raises without swallowing errors.

---

## 2. Module Specifications & Public API Definitions

### 2.1 `src/ledger_store/contracts.py`

Defines immutable-style, strictly validated Pydantic v2 models for ledger records.

```python
from pydantic import BaseModel, ConfigDict, Field


class AccountRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)


class TransferReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)
```

**Contract Invariants**:
- `extra="forbid"` rejects any unknown/unexpected fields during model instantiation or JSON deserialization (Constitution Article IV).
- `strict=True` ensures `balance_cents`, `sender_balance_cents`, `recipient_balance_cents`, and `amount_cents` accept only exact Python `int` values—rejecting `bool` (`True`/`False`), `float` (`100.0`), and numeric strings (`"100"`).
- Numeric bounds (`ge=0` for balances, `gt=0` for `amount_cents`) enforce domain invariants at the model boundary.

---

### 2.2 `src/ledger_store/repository.py`

Provides schema initialization and CRUD/transfer operations over a caller-supplied `sqlite3.Connection`.

#### Public Function Signatures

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

#### Internal Helpers

- `_validate_non_empty_id(value: object, field_name: str) -> str`
  - Verifies `isinstance(value, str)` and `value.strip() != ""`.
  - Preserves the exact string value (no silent mutation/stripping of valid IDs containing characters) while rejecting empty strings, whitespace-only strings, and non-strings with a descriptive `ValueError`.
- `_validate_exact_int(value: object, field_name: str, *, min_value: int) -> int`
  - Verifies `isinstance(value, int) and not isinstance(value, bool)` so `bool` and `float` are explicitly rejected with `ValueError`.
  - Verifies `value >= min_value`; raises `ValueError` if violated.
- `_atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]` (context manager via `contextlib.contextmanager`)
  - Handles both standalone connections (default `isolation_level=""` or autocommit `isolation_level=None`) and connections with an already-active outer transaction:
    - If `conn.in_transaction` is `False`: executes `BEGIN IMMEDIATE`, yields control, commits with `COMMIT` on normal exit, or executes `ROLLBACK` on any exception before re-raising.
    - If `conn.in_transaction` is `True`: creates `SAVEPOINT ledger_op`, yields control, executes `RELEASE SAVEPOINT ledger_op` on normal exit, or executes `ROLLBACK TO SAVEPOINT ledger_op` followed by `RELEASE SAVEPOINT ledger_op` on any exception before re-raising.
  - Guarantees zero partial mutations and never swallows exceptions (REQ-16, Constitution Article V).

---

### 2.3 `src/ledger_store/__init__.py`

Re-exports the public API surface with an explicit `__all__` list:

```python
from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

__all__ = [
    "AccountRecord",
    "TransferReceipt",
    "create_account",
    "get_account",
    "init_ledger_schema",
    "transfer_cents",
]
```

---

## 3. Database Schema Design

`init_ledger_schema(conn)` creates two normalized tables using `CREATE TABLE IF NOT EXISTS` for idempotent initialization (REQ-01, REQ-02).

```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY,
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    CHECK (sender_id != recipient_id)
);
```

### Schema Constraints & Defense-in-Depth
- `PRAGMA foreign_keys = ON` is executed prior to DDL when not inside an active transaction so SQLite enforces foreign key references on `transfers`.
- `accounts.account_id` is `PRIMARY KEY`, guaranteeing account uniqueness.
- `accounts.balance_cents` has `CHECK (balance_cents >= 0)`, preventing negative balances even at the storage engine level.
- `transfers.tx_id` is `PRIMARY KEY`, guaranteeing transaction deduplication.
- `transfers.amount_cents` has `CHECK (amount_cents > 0)` and `CHECK (sender_id != recipient_id)`, mirroring application-level invariants.

---

## 4. Algorithms & Control Flow

### 4.1 `init_ledger_schema(conn)`
1. If `not conn.in_transaction`, execute `PRAGMA foreign_keys = ON`.
2. Inside `_atomic_transaction(conn)`, execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)`.
3. Return `None`.

### 4.2 `create_account(conn, account_id, initial_cents)`
1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")` (REQ-04).
2. Validate `initial_cents` via `_validate_exact_int(initial_cents, "initial_cents", min_value=0)` (REQ-05).
3. Construct `record = AccountRecord(account_id=account_id, balance_cents=initial_cents)` to validate contract invariants.
4. Inside `_atomic_transaction(conn)`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)` (REQ-03, REQ-17).
   - If `sqlite3.IntegrityError` is raised (duplicate `account_id`), translate and raise `ValueError(f"Account already exists: {account_id!r}") from exc` (REQ-06); `_atomic_transaction` rolls back cleanly.
5. Return `record`.

### 4.3 `get_account(conn, account_id)`
1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")` (REQ-08).
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)` (REQ-07, REQ-17).
3. Fetch a single row (`cursor.fetchone()`). If `row is None`, raise `ValueError(f"Account not found: {account_id!r}")` (REQ-08).
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

### 4.4 `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)`
1. **Fail-Fast Input Validation** (before touching the database):
   - Validate `tx_id`, `sender_id`, `recipient_id` via `_validate_non_empty_id` (REQ-12).
   - Validate `amount_cents` via `_validate_exact_int(amount_cents, "amount_cents", min_value=1)` (REQ-10).
   - Verify `sender_id != recipient_id`; otherwise raise `ValueError("Cannot transfer to the same account")` (REQ-11).
2. **Atomic Execution** inside `_atomic_transaction(conn)` (REQ-09, REQ-16):
   - **Deduplication check**: `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`. If a row exists, raise `ValueError(f"Duplicate transaction ID: {tx_id!r}")` (REQ-14).
   - **Account existence & balance lookup**:
     - `SELECT balance_cents FROM accounts WHERE account_id = ?` for `sender_id`. If `None`, raise `ValueError(f"Sender account not found: {sender_id!r}")` (REQ-13).
     - `SELECT balance_cents FROM accounts WHERE account_id = ?` for `recipient_id`. If `None`, raise `ValueError(f"Recipient account not found: {recipient_id!r}")` (REQ-13).
   - **Overdraft check**: If `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds in account {sender_id!r}: balance={sender_balance}, requested={amount_cents}")` (REQ-15).
   - **Exact integer balance computation** (REQ-18):
     - `new_sender_balance: int = sender_balance - amount_cents`
     - `new_recipient_balance: int = recipient_balance + amount_cents`
     - Conservation invariant: `sender_balance + recipient_balance == new_sender_balance + new_recipient_balance`.
   - **Atomic mutations** (all parameterized with `?`, REQ-17):
     - `UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ? AND balance_cents >= ?` with `(amount_cents, sender_id, amount_cents)`. Verify `cursor.rowcount == 1`; if not, raise `ValueError("Failed to debit sender account due to insufficient funds")`.
     - `UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?` with `(amount_cents, recipient_id)`. Verify `cursor.rowcount == 1`; if not, raise `ValueError("Failed to credit recipient account")`.
     - `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`. Catch `sqlite3.IntegrityError` and raise `ValueError(f"Transfer constraint violation for tx_id={tx_id!r}") from exc`.
   - Construct `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.
3. On normal exit of `_atomic_transaction`, commit (or release savepoint) and return the `TransferReceipt`.
4. On any exception (including `ValueError` or `sqlite3.Error`), roll back all writes and propagate the exception unchanged.

---

## 5. Error-Handling Matrix

| Condition | Function(s) | Exception Raised | Database State |
| :--- | :--- | :--- | :--- |
| Empty or whitespace-only ID (`""`, `"   "`) | `create_account`, `get_account`, `transfer_cents` | `ValueError` | Unmodified |
| Non-string ID | `create_account`, `get_account`, `transfer_cents` | `ValueError` | Unmodified |
| Negative `initial_cents` (`< 0`) | `create_account` | `ValueError` | Unmodified |
| Non-positive `amount_cents` (`<= 0`) | `transfer_cents` | `ValueError` | Unmodified |
| Non-int cents (`float`, `bool`, `str`, `None`) | `create_account`, `transfer_cents` | `ValueError` | Unmodified |
| Duplicate `account_id` | `create_account` | `ValueError` | Existing balance preserved |
| Unknown `account_id` / `sender_id` / `recipient_id` | `get_account`, `transfer_cents` | `ValueError` | Unmodified |
| Self-transfer (`sender_id == recipient_id`) | `transfer_cents` | `ValueError` | Unmodified |
| Duplicate `tx_id` | `transfer_cents` | `ValueError` | Unmodified |
| Overdraft (`amount_cents > sender.balance_cents`) | `transfer_cents` | `ValueError` | Unmodified |
| Unexpected SQLite error mid-transfer (e.g., trigger/table failure) | `transfer_cents` | Original `sqlite3.Error` | Rolled back completely |
| Unexpected extra field on `AccountRecord` / `TransferReceipt` | Model instantiation | `pydantic.ValidationError` (subclass of `ValueError`) | N/A |

---

## 6. Verification & Test Strategy (`tests/test_ledger_store.py`)

Unit tests authored with `pytest` using in-memory SQLite (`sqlite3.connect(":memory:")`) will cover:

1. **Schema Idempotency**: Calling `init_ledger_schema` multiple times preserves existing accounts and transfers (REQ-01, REQ-02).
2. **Account Lifecycle**: Creating accounts with `0` and positive integer balances, retrieving via `get_account`, rejecting empty/whitespace IDs, negative balances, `bool`/`float` balances, and duplicate IDs (REQ-03 through REQ-08).
3. **Atomic Transfers & Conservation**: Normal transfer, full-balance drain (`sender_balance_cents == 0`), exact integer conservation across multi-hop transfer chains (REQ-09, REQ-18).
4. **Transfer Rejections**: Non-positive amounts (`0`, `-50`), `bool`/`float` amounts, self-transfer, unknown sender, unknown recipient, duplicate `tx_id`, overdraft by 1 cent—verifying balances and `transfers` table remain untouched (REQ-10 through REQ-15).
5. **Mid-Transfer Rollback**: Installing a SQLite `BEFORE INSERT ON transfers` trigger that calls `RAISE(ABORT, 'simulated failure')` to prove that a mid-transfer database error rolls back the sender debit and recipient credit completely and propagates `sqlite3.IntegrityError`/`sqlite3.DatabaseError` without swallowing it (REQ-16).
6. **SQL Injection Resistance**: Creating, querying, and transferring with payloads like `"bob'; DROP TABLE accounts; --"` and verifying literal storage and table integrity (REQ-17).
7. **Pydantic Contract Strictness**: Verifying `AccountRecord` and `TransferReceipt` reject extra fields (`extra="forbid"`) and reject `float`/`bool` coercion (Article II, Article IV).
