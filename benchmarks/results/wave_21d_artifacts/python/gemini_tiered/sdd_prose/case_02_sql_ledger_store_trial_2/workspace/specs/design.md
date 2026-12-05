# Design Document: SQLite Ledger Store (`ledger_store`)

## 1. Architecture Overview

The `ledger_store` package is a lightweight, Python 3.14 SQLite-backed financial ledger designed around strict integer-cent accounting, Pydantic v2 data contracts, parameterized SQL execution, and atomic transactions.

### Package & Module Layout

```
src/
  ledger_store/
    __init__.py        # Public re-exports for contracts and repository functions
    contracts.py       # Strict Pydantic BaseModel data contracts
    repository.py      # SQLite schema DDL, input validation, and atomic persistence
tests/
  test_ledger_store.py # Comprehensive pytest suite covering REQ-1 through REQ-18
```

### Module Responsibilities & Dependency Direction

```mermaid
flowchart LR
    Init["ledger_store/__init__.py"] --> Contracts["ledger_store/contracts.py"]
    Init --> Repo["ledger_store/repository.py"]
    Repo --> Contracts
    Repo --> SQLite["stdlib sqlite3"]
    Tests["tests/test_ledger_store.py"] --> Repo
    Tests --> Contracts
```

- **`contracts.py`**: Pure data layer with zero database or I/O dependencies. Defines immutable-style, strictly validated `BaseModel` records (`AccountRecord`, `TransferReceipt`).
- **`repository.py`**: Persistence and transaction boundary layer. Owns schema initialization, parameter validation, parameterized SQLite queries (`?`), atomic transaction control, and translation of domain/database violations into descriptive `ValueError` exceptions.
- **`__init__.py`**: Package marker that re-exports the public symbols (`AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, `transfer_cents`) via `__all__`.

---

## 2. Public Type & Function Definitions

### 2.1 `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class AccountRecord(BaseModel):
    """Immutable snapshot of a ledger account balance in exact integer cents."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)


class TransferReceipt(BaseModel):
    """Result of a committed atomic transfer between two ledger accounts."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)
```

#### Contract Validation Guarantees
- `extra="forbid"` rejects any unexpected or misspelled fields during model construction or JSON deserialization (Constitution Article IV).
- `strict=True` enforces exact Python types: `float` (e.g., `100.0`, `10.5`), `bool` (`True`/`False`), and numeric `str` values are rejected for all `int` cent fields (Constitution Articles II & III).
- Numeric bounds (`ge=0` for balances, `gt=0` for `amount_cents`) enforce domain invariants at the type boundary.

### 2.2 `src/ledger_store/repository.py`

```python
import sqlite3
from ledger_store.contracts import AccountRecord, TransferReceipt


def init_ledger_schema(conn: sqlite3.Connection) -> None: ...
def create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord: ...
def get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord: ...
def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt: ...
```

### 2.3 `src/ledger_store/__init__.py`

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
    "init_ledger_schema",
    "create_account",
    "get_account",
    "transfer_cents",
]
```

---

## 3. SQLite Schema Design

`init_ledger_schema(conn)` enables foreign key enforcement on the connection and idempotently creates two tables using `CREATE TABLE IF NOT EXISTS`:

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY NOT NULL,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY NOT NULL,
    sender_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts(account_id),
    CHECK (sender_id <> recipient_id)
);
```

### Schema Invariants
- **Primary Keys**: `accounts.account_id` and `transfers.tx_id` enforce uniqueness at the storage engine level.
- **Integer Columns**: `balance_cents` and `amount_cents` use SQLite `INTEGER` affinity; no `REAL` or floating-point columns exist.
- **Defense-in-Depth Constraints**: `CHECK (balance_cents >= 0)`, `CHECK (amount_cents > 0)`, `CHECK (sender_id <> recipient_id)`, and `FOREIGN KEY` constraints mirror application-layer checks so even direct SQL mutations cannot violate ledger integrity.

---

## 4. Algorithms & Control Flow

### 4.1 Internal Validation Helpers

To keep repository functions concise and avoid duplicated validation branches:

1. **`_validate_identifier(value: str, field_name: str) -> str`**
   - Verifies `isinstance(value, str)` and `bool(value.strip())`.
   - Raises `ValueError(f"{field_name} must be a non-empty, non-whitespace string")` on failure.
   - Returns `value` unmodified (preserving exact caller-supplied characters, including safe literal handling of SQL metacharacters).

2. **`_validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int`**
   - Rejects `bool` and non-`int` types (`isinstance(value, bool) or not isinstance(value, int)`), raising `ValueError(f"{field_name} must be an integer")`.
   - If `allow_zero` is `True` and `value < 0`: raises `ValueError(f"{field_name} must be non-negative, got {value}")`.
   - If `allow_zero` is `False` and `value <= 0`: raises `ValueError(f"{field_name} must be positive, got {value}")`.
   - Returns `value`.

### 4.2 Atomic Transaction Context Manager (`_atomic_transaction`)

Python's `sqlite3.Connection` may be configured with default legacy transaction control (`isolation_level=""`), autocommit (`isolation_level=None` or `autocommit=True`), or an already-open caller transaction (`conn.in_transaction is True`). To guarantee atomicity across all modes without causing `OperationalError: cannot start a transaction within a transaction`:

```python
@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    if conn.in_transaction:
        conn.execute("SAVEPOINT ledger_tx")
        try:
            yield
        except BaseException:
            conn.execute("ROLLBACK TO SAVEPOINT ledger_tx")
            conn.execute("RELEASE SAVEPOINT ledger_tx")
            raise
        else:
            conn.execute("RELEASE SAVEPOINT ledger_tx")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
```

- **`BEGIN IMMEDIATE`**: Acquires a write lock upfront on SQLite databases, preventing read-then-write race conditions and mid-transaction `SQLITE_BUSY` deadlocks.
- **Guaranteed Rollback**: Any exception (including `ValueError`, `sqlite3.IntegrityError`, or `sqlite3.DatabaseError`) triggers an immediate `ROLLBACK` (or `ROLLBACK TO SAVEPOINT`) and re-raises without swallowing the error (Constitution Article V, REQ-18).

### 4.3 `init_ledger_schema(conn)`

1. Execute `PRAGMA foreign_keys = ON`.
2. Inside `_atomic_transaction(conn)`: execute `CREATE TABLE IF NOT EXISTS accounts ...` and `CREATE TABLE IF NOT EXISTS transfers ...`.
3. Return `None`.

### 4.4 `create_account(conn, account_id, initial_cents)`

1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-5).
2. Validate `initial_cents` via `_validate_cents(initial_cents, "initial_cents", allow_zero=True)` (REQ-6).
3. Inside `_atomic_transaction(conn)`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)` (REQ-2, REQ-4).
   - On `sqlite3.IntegrityError`: raise `ValueError(f"Account '{account_id}' already exists") from exc` (REQ-7).
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 4.5 `get_account(conn, account_id)`

1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-9).
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)` (REQ-2).
3. Fetch one row (`cursor.fetchone()`).
4. If `row is None`: raise `ValueError(f"Account '{account_id}' does not exist")` (REQ-9).
5. Return `AccountRecord(account_id=row[0], balance_cents=row[1])` (REQ-8).

### 4.6 `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)`

1. **Input Validation (fail-fast before opening transaction)**:
   - Validate `tx_id`, `sender_id`, and `recipient_id` via `_validate_identifier` (REQ-13).
   - If `sender_id == recipient_id`: raise `ValueError(f"Cannot transfer from account '{sender_id}' to itself")` (REQ-14).
   - Validate `amount_cents` via `_validate_cents(amount_cents, "amount_cents", allow_zero=False)` (REQ-12).
2. **Atomic Execution inside `_atomic_transaction(conn)`**:
   - Query sender: `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(sender_id,)`.
     - If `None`: raise `ValueError(f"Sender account '{sender_id}' does not exist")` (REQ-15).
   - Query recipient: `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(recipient_id,)`.
     - If `None`: raise `ValueError(f"Recipient account '{recipient_id}' does not exist")` (REQ-15).
   - Extract integer balances `sender_balance: int` and `recipient_balance: int`.
   - Check funds: if `amount_cents > sender_balance`, raise `ValueError(f"Insufficient funds in account '{sender_id}': balance {sender_balance} < amount {amount_cents}")` (REQ-17).
   - Record transfer first to enforce `tx_id` uniqueness atomically:
     `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     - On `sqlite3.IntegrityError`: raise `ValueError(f"Transaction '{tx_id}' already exists") from exc` (REQ-16).
   - Compute exact integer post-transfer balances (REQ-3, REQ-11):
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
   - Debit sender:
     `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_sender_balance, sender_id)`.
   - Credit recipient:
     `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_recipient_balance, recipient_id)`.
3. Return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)` (REQ-10).

#### Cent Conservation Proof (REQ-11)
For any valid transfer with integer `sender_balance`, `recipient_balance`, and `amount_cents`:
- `new_sender_balance + new_recipient_balance = (sender_balance - amount_cents) + (recipient_balance + amount_cents) = sender_balance + recipient_balance`.
- Because Python `int` has arbitrary precision and no `float` conversion occurs, total cents are strictly conserved without rounding or overflow.

---

## 5. Error-Handling Matrix

| Condition | Triggering Function(s) | Exception Raised | Database State After Failure |
|---|---|---|---|
| Empty or whitespace-only `account_id`, `tx_id`, `sender_id`, `recipient_id` | `create_account`, `get_account`, `transfer_cents` | `ValueError` | Unchanged (rejected before write) |
| `initial_cents < 0`, `float`, or `bool` | `create_account` | `ValueError` | Unchanged (rejected before write) |
| `amount_cents <= 0`, `float`, or `bool` | `transfer_cents` | `ValueError` | Unchanged (rejected before write) |
| Duplicate `account_id` | `create_account` | `ValueError` (wrapping `sqlite3.IntegrityError`) | Rolled back; existing account untouched |
| Unknown `account_id` | `get_account` | `ValueError` | Unchanged (read-only) |
| `sender_id == recipient_id` | `transfer_cents` | `ValueError` | Unchanged (rejected before write) |
| Unknown `sender_id` or `recipient_id` | `transfer_cents` | `ValueError` | Rolled back; no mutations |
| `amount_cents > sender.balance_cents` | `transfer_cents` | `ValueError` | Rolled back; balances and `transfers` unchanged |
| Duplicate `tx_id` | `transfer_cents` | `ValueError` (wrapping `sqlite3.IntegrityError`) | Rolled back; balances unchanged |
| Mid-transfer SQLite error (e.g., trigger/constraint/I/O error) | `transfer_cents`, `create_account` | Original `sqlite3.Error` (or `ValueError` for integrity) | Rolled back via `_atomic_transaction`; zero partial mutations |
| Extra fields or `float`/`bool` on Pydantic models | `AccountRecord`, `TransferReceipt` | `pydantic.ValidationError` | N/A (in-memory validation) |

---

## 6. Security & Engineering Constitution Alignment

- **Article I (Specification Primacy)**: Exact package path (`ledger_store`), module layout (`contracts.py`, `repository.py`), class/field names, and function signatures match `spec.md` verbatim.
- **Article II (Type Safety)**: Full Python 3.14 type annotations on all public and private functions; strict Pydantic `BaseModel` contracts.
- **Article III (Exact Integer Arithmetic)**: Strict `int` validation (explicitly excluding `bool` and `float`) paired with SQLite `INTEGER` columns.
- **Article IV (Security & Input Containment)**: 100% parameterized SQLite `?` placeholders; zero string interpolation in SQL; `extra="forbid"` on all Pydantic models.
- **Article V (Fault Handling)**: Descriptive `ValueError` messages on all domain errors; zero bare or silent `except` blocks; guaranteed rollback on all exceptions.
- **Article VI (Cohesion)**: Clean separation between `contracts.py` (data shapes) and `repository.py` (persistence), with small focused validation/transaction helpers.
- **Article VII (Verification)**: Unit tests in `tests/test_ledger_store.py` covering every requirement and edge case.

---

## 7. Verification & Test Plan (`tests/test_ledger_store.py`)

Tests will use `pytest` fixtures providing fresh in-memory SQLite connections (`sqlite3.connect(":memory:")`) initialized via `init_ledger_schema(conn)`:

1. **Schema Initialization (REQ-1)**: Idempotent repeated calls to `init_ledger_schema(conn)` succeed and preserve existing rows.
2. **Contract Strictness (REQ-3, Article IV)**: `AccountRecord` and `TransferReceipt` reject extra fields, `float` cent values, `bool` cent values, and negative balances / non-positive transfer amounts.
3. **Account Creation & Retrieval (REQ-4..REQ-9)**:
   - Create with positive balance and zero balance; retrieve exact `AccountRecord`.
   - Reject empty/whitespace `account_id`, negative `initial_cents`, `float`/`bool` `initial_cents`, and duplicate `account_id` (verifying original balance is unchanged).
   - Reject `get_account` for unknown and empty `account_id`.
4. **Atomic Transfers & Cent Conservation (REQ-10..REQ-18)**:
   - Valid transfer returns exact `TransferReceipt`, updates both balances, records row in `transfers`, and conserves total cents.
   - Reject `amount_cents <= 0`, `float`/`bool` amounts, empty/whitespace `tx_id`/`sender_id`/`recipient_id`, self-transfers, unknown sender, unknown recipient, duplicate `tx_id`, and overdrafts (`amount_cents > sender.balance_cents`) with zero mutations.
   - **Atomicity / Rollback Test (REQ-18)**: Simulate a mid-transfer database failure (e.g., via a SQLite `BEFORE UPDATE` trigger raising `ABORT` on the recipient credit step) and assert that the transfer raises an error, the `transfers` row is not persisted, and the sender's balance is fully rolled back.
5. **SQL Injection Resistance (REQ-2)**: Pass SQL metacharacter payloads (e.g., `"alice'; DROP TABLE accounts; --"`) as `account_id` and `tx_id` across `create_account`, `get_account`, and `transfer_cents`, confirming literal storage and intact schema.
