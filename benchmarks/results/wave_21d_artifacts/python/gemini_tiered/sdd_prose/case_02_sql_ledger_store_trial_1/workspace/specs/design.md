# Design Document: `ledger_store` SQLite Ledger Package

## 1. Architectural Overview

`ledger_store` is a Python 3.14 SQLite-backed financial ledger package designed around strict specification fidelity, exact integer cent conservation, parameterized SQL security, and atomic transaction guarantees.

### Core Architectural Principles
- **Exact Integer Accounting**: All monetary values (`balance_cents`, `initial_cents`, `amount_cents`, `sender_balance_cents`, `recipient_balance_cents`) are strictly Python `int` values (explicitly rejecting `bool` and `float`). No floating-point arithmetic is performed anywhere in the package.
- **Parameterized SQL Exclusively**: Every SQL statement in `src/ledger_store/repository.py` uses SQLite `?` placeholders for all dynamic values. User-supplied identifiers are never interpolated into SQL strings.
- **Atomic Transactions with Full Rollback**: Every mutating operation executes within an atomic SQLite transaction boundary. Any validation failure, constraint violation, or runtime error rolls back all database mutations so total ledger cents remain strictly conserved.
- **Strict Boundary Contracts**: Public return records are modeled with `pydantic.BaseModel` configured with `ConfigDict(extra="forbid")`, rejecting unexpected fields.
- **Cohesive Module Separation**: Data contracts (`contracts.py`) are decoupled from SQLite persistence and transaction logic (`repository.py`), while `__init__.py` exposes the clean public API surface.

---

## 2. Package Layout & Module Architecture

```
src/
└── ledger_store/
    ├── __init__.py       # Public package re-exports (__all__)
    ├── contracts.py      # Pydantic v2 data models (AccountRecord, TransferReceipt)
    └── repository.py     # SQLite schema DDL, input validation, account & transfer operations
tests/
└── test_ledger_store.py  # pytest unit test suite covering REQ-001 through REQ-019
```

### Module Responsibilities

| Module | Responsibility |
| --- | --- |
| `src/ledger_store/__init__.py` | Re-exports `AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` via `__all__`. |
| `src/ledger_store/contracts.py` | Defines immutable-contract Pydantic v2 models (`AccountRecord`, `TransferReceipt`) with `extra="forbid"`. |
| `src/ledger_store/repository.py` | Manages SQLite schema initialization, strict input validation helpers, parameterized SQL queries, and atomic transaction control. |
| `tests/test_ledger_store.py` | Verifies all functional requirements, error paths, rollback atomicity, SQL injection resilience, and contract validation. |

---

## 3. Exact Public API Definitions

### 3.1 Data Contracts (`src/ledger_store/contracts.py`)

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

- Both models inherit from `pydantic.BaseModel` with `model_config = ConfigDict(extra="forbid")` (REQ-018).
- Instantiating either model with unknown keyword arguments raises `pydantic.ValidationError`.

### 3.2 Repository Functions (`src/ledger_store/repository.py`)

```python
import sqlite3
from ledger_store.contracts import AccountRecord, TransferReceipt


def init_ledger_schema(conn: sqlite3.Connection) -> None: ...
def create_account(
    conn: sqlite3.Connection, account_id: str, initial_cents: int
) -> AccountRecord: ...
def get_account(
    conn: sqlite3.Connection, account_id: str
) -> AccountRecord: ...
def transfer_cents(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> TransferReceipt: ...
```

### 3.3 Package Exports (`src/ledger_store/__init__.py`)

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

## 4. Database Schema Design

`init_ledger_schema(conn)` enables SQLite foreign key enforcement (`PRAGMA foreign_keys = ON`) and idempotently creates two tables using `CREATE TABLE IF NOT EXISTS`:

### 4.1 `accounts` Table

```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(account_id)) > 0),
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);
```

- `account_id`: Primary key enforcing uniqueness (REQ-001, REQ-006) and rejecting empty/whitespace values at the database layer as defense-in-depth.
- `balance_cents`: Exact SQLite `INTEGER` with `CHECK (balance_cents >= 0)` preventing negative balances at the storage layer (REQ-001).

### 4.2 `transfers` Table

```sql
CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(tx_id)) > 0),
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    CHECK (sender_id != recipient_id)
);
```

- `tx_id`: Primary key enforcing transfer idempotency/uniqueness (REQ-001, REQ-014).
- `sender_id` / `recipient_id`: Foreign keys referencing `accounts(account_id)` with `CHECK (sender_id != recipient_id)` (REQ-011, REQ-013).
- `amount_cents`: Exact SQLite `INTEGER` with `CHECK (amount_cents > 0)` (REQ-001, REQ-010).

---

## 5. Internal Validation Helpers & Algorithms

### 5.1 Shared Input Validators (`src/ledger_store/repository.py`)

To keep validation cohesive and prevent duplicated checks:

1. **`_validate_identifier(value: str, field_name: str) -> str`**
   - Verifies `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` on failure.
   - Returns `value` verbatim (preserving literal characters, including SQL metacharacters such as quotes or semicolons, without mutation).

2. **`_validate_exact_int(value: int, field_name: str) -> int`**
   - Verifies `isinstance(value, int) and not isinstance(value, bool)` (since `bool` subclasses `int` in Python, `True`/`False` must be explicitly rejected alongside `float`, `str`, `None`, etc.).
   - Raises `ValueError(f"{field_name} must be an exact integer")` on failure.
   - Returns `value`.

### 5.2 Transaction Atomicity Helper (`_atomic_savepoint`)

To guarantee atomicity across both default `sqlite3` connections (`isolation_level=""`) and autocommit connections (`isolation_level=None`) as well as nested caller transactions:

```python
from collections.abc import Iterator
from contextlib import contextmanager

@contextmanager
def _atomic_savepoint(conn: sqlite3.Connection, name: str) -> Iterator[None]:
    conn.execute(f"SAVEPOINT {name}")
    try:
        yield
    except Exception:
        conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
        conn.execute(f"RELEASE SAVEPOINT {name}")
        raise
    else:
        conn.execute(f"RELEASE SAVEPOINT {name}")
```

- Note: `name` is an internal hardcoded constant identifier (e.g., `"ledger_create_account"`, `"ledger_transfer_cents"`), never user input.
- If no outer transaction is active, SQLite starts a transaction on `SAVEPOINT` and commits it on `RELEASE SAVEPOINT`. On any exception, `ROLLBACK TO SAVEPOINT` + `RELEASE SAVEPOINT` reverts all changes completely before re-raising.

### 5.3 Function Algorithms

#### `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Execute `PRAGMA foreign_keys = ON`.
2. Inside `_atomic_savepoint(conn, "ledger_init_schema")`, execute the `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)` DDL statements.
3. Return `None`. Repeated invocations succeed idempotently without modifying existing rows (REQ-001, REQ-002).

#### `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-004).
2. Validate `initial_cents` via `_validate_exact_int(initial_cents, "initial_cents")` and verify `initial_cents >= 0`; otherwise raise `ValueError("initial_cents must be >= 0")` (REQ-005).
3. Inside `_atomic_savepoint(conn, "ledger_create_account")`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)` (REQ-003, REQ-017).
   - Catch `sqlite3.IntegrityError as exc` and raise `ValueError(f"Account already exists: {account_id}") from exc` (REQ-006).
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

#### `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-008).
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)` (REQ-007, REQ-017).
3. Fetch one row via `cursor.fetchone()`. If `row is None`, raise `ValueError(f"Account not found: {account_id}")` (REQ-008).
4. Return `AccountRecord(account_id=row[0], balance_cents=int(row[1]))`.

#### `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. **Pre-transaction validation** (zero database interaction on invalid input):
   - Validate `tx_id`, `sender_id`, `recipient_id` via `_validate_identifier` (REQ-012).
   - Verify `sender_id != recipient_id`; otherwise raise `ValueError("Cannot transfer to the same account")` (REQ-011).
   - Validate `amount_cents` via `_validate_exact_int(amount_cents, "amount_cents")` and verify `amount_cents > 0`; otherwise raise `ValueError("amount_cents must be > 0")` (REQ-010, REQ-019).
2. **Atomic execution** inside `_atomic_savepoint(conn, "ledger_transfer_cents")`:
   - Check for duplicate transaction ID:
     `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`.
     If a row is returned, raise `ValueError(f"Duplicate transaction ID: {tx_id}")` (REQ-014).
   - Load sender balance:
     `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(sender_id,)`.
     If `None`, raise `ValueError(f"Sender account not found: {sender_id}")` (REQ-013).
   - Load recipient balance:
     `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(recipient_id,)`.
     If `None`, raise `ValueError(f"Recipient account not found: {recipient_id}")` (REQ-013).
   - Check sufficient funds using exact integer arithmetic:
     `sender_balance = int(sender_row[0])`
     `recipient_balance = int(recipient_row[0])`
     If `amount_cents > sender_balance`, raise `ValueError(f"Insufficient funds in account '{sender_id}': balance={sender_balance}, requested={amount_cents}")` (REQ-015).
   - Compute new balances strictly with `int` arithmetic (REQ-019):
     `new_sender_balance = sender_balance - amount_cents`
     `new_recipient_balance = recipient_balance + amount_cents`
   - Persist debit, credit, and transfer record using parameterized SQL (REQ-009, REQ-017):
     - `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_sender_balance, sender_id)`
     - `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_recipient_balance, recipient_id)`
     - `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`
   - Catch `sqlite3.IntegrityError as exc` and raise `ValueError(f"Transfer integrity violation for tx_id '{tx_id}': {exc}") from exc`, which triggers `_atomic_savepoint` rollback (REQ-014, REQ-016).
3. Return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.

---

## 6. Error Handling & Invariant Matrix

| Operation | Condition | Exception Raised | Database State Guarantee |
| --- | --- | --- | --- |
| `create_account` | Empty/whitespace `account_id` | `ValueError` | No mutation |
| `create_account` | `initial_cents < 0`, `bool`, `float`, or non-`int` | `ValueError` | No mutation |
| `create_account` | Duplicate `account_id` | `ValueError` | Existing account unchanged |
| `get_account` | Empty/whitespace or unknown `account_id` | `ValueError` | Read-only |
| `transfer_cents` | Empty/whitespace `tx_id`, `sender_id`, or `recipient_id` | `ValueError` | No mutation |
| `transfer_cents` | `sender_id == recipient_id` | `ValueError` | No mutation |
| `transfer_cents` | `amount_cents <= 0`, `bool`, `float`, or non-`int` | `ValueError` | No mutation |
| `transfer_cents` | Unknown `sender_id` or `recipient_id` | `ValueError` | No mutation |
| `transfer_cents` | Duplicate `tx_id` | `ValueError` | Balances and transfers unchanged |
| `transfer_cents` | `amount_cents > sender_balance_cents` | `ValueError` | Balances and transfers unchanged |
| `transfer_cents` | Any mid-transaction SQLite error | `ValueError` / `sqlite3.Error` | Full savepoint rollback; total cents strictly conserved |
| `AccountRecord` / `TransferReceipt` | Unexpected extra field | `pydantic.ValidationError` | N/A |

- Silent exception swallowing (`except Exception: pass`) is strictly prohibited.
- All `sqlite3.IntegrityError` exceptions arising from domain constraints are translated to descriptive `ValueError` exceptions with exception chaining (`raise ValueError(...) from exc`).

---

## 7. Security & Arithmetic Safeguards

- **SQL Injection Prevention (REQ-017)**: Every query binds values through `?` placeholders passed as tuples to `conn.execute(sql, params)`. Strings such as `"acct'; DROP TABLE accounts; --"` are stored and matched strictly as literal text.
- **Exact Cent Conservation (REQ-019)**:
  - `new_sender_balance + new_recipient_balance == (sender_balance - amount_cents) + (recipient_balance + amount_cents) == sender_balance + recipient_balance`.
  - Rejecting `bool` (`isinstance(v, bool)`) prevents `True` (`1`) or `False` (`0`) from silently passing `isinstance(v, int)`.
  - Rejecting `float` prevents binary floating-point rounding drift.
- **Schema-Level Defense in Depth**: SQLite `PRIMARY KEY`, `NOT NULL`, `FOREIGN KEY`, and `CHECK` constraints mirror application-level validation so invariants hold even under concurrent or direct database inspection.

---

## 8. Verification & Test Plan (`tests/test_ledger_store.py`)

Unit tests using `pytest` and in-memory SQLite connections (`sqlite3.connect(":memory:")`) will verify all requirements and acceptance scenarios:

1. **Schema Initialization (REQ-001, REQ-002)**:
   - Calling `init_ledger_schema(conn)` twice succeeds idempotently and preserves existing accounts.
2. **Account Creation & Retrieval (REQ-003–REQ-008)**:
   - Create account with positive balance and retrieve via `get_account`.
   - Create account with zero initial balance (`0`).
   - Reject empty/whitespace `account_id`, negative `initial_cents`, `float` and `bool` `initial_cents`, and duplicate `account_id` with `ValueError` without altering existing rows.
   - Reject unknown or empty `account_id` in `get_account` with `ValueError`.
3. **Atomic Transfers & Conservation (REQ-009–REQ-016, REQ-019)**:
   - Valid transfer returns exact `TransferReceipt`, updates both balances, and strictly conserves sum of balances.
   - Reject `amount_cents == 0`, negative `amount_cents`, `float`, and `bool` amounts.
   - Reject self-transfer (`sender_id == recipient_id`).
   - Reject empty/whitespace `tx_id`, `sender_id`, `recipient_id`.
   - Reject missing sender or missing recipient.
   - Reject duplicate `tx_id` without re-debiting or re-crediting.
   - Reject overdraft (`amount_cents > sender_balance_cents`) with zero partial mutation and no transfer row inserted.
   - Verify mid-transaction failure rollback (e.g., via a SQLite trigger raising `ABORT` on `transfers` insert) leaves sender and recipient balances completely unchanged.
4. **Security & Contract Validation (REQ-017, REQ-018)**:
   - SQL injection payload in `account_id` is stored and retrieved literally; `accounts` and `transfers` tables remain intact.
   - `AccountRecord` and `TransferReceipt` raise `pydantic.ValidationError` when passed unexpected extra fields.
