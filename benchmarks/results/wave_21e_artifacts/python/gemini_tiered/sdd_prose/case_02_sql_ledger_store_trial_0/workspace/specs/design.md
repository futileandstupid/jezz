# Design Document: `ledger_store` SQLite Ledger Package

## 1. Architecture Overview

`ledger_store` is a Python 3.14 package implementing a strongly typed, atomic, integer-cent SQLite ledger. It separates immutable data contracts from SQLite persistence and transaction management to satisfy single-responsibility cohesion (Article VI) and strict specification primacy (Article I).

### Package & Module Layout

```
src/
  ledger_store/
    __init__.py        # Package exports for contracts and repository functions
    contracts.py       # Pydantic v2 BaseModel definitions (AccountRecord, TransferReceipt)
    repository.py      # SQLite schema DDL, input validation helpers, atomic ledger operations
tests/
  test_ledger_store.py # pytest unit tests covering normal flows, atomicity, and edge cases
```

### Dependency Boundaries

- `ledger_store.contracts` depends only on `pydantic` (`BaseModel`, `ConfigDict`, `StrictInt`, or explicit validation) and Python standard library.
- `ledger_store.repository` depends on `sqlite3` (standard library) and `ledger_store.contracts`.
- `ledger_store.__init__` re-exports the public symbols (`AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, `transfer_cents`) via `__all__` for ergonomic imports while preserving direct submodule imports.

---

## 2. Public Data Contracts (`src/ledger_store/contracts.py`)

All structured domain records use `pydantic.BaseModel` with `ConfigDict(extra="forbid")` to reject unexpected fields (Article II & Article IV).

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

### Field Semantics

- **`AccountRecord`** (REQ-001)
  - `account_id: str` — Unique non-empty account identifier.
  - `balance_cents: int` — Exact non-negative integer cent balance.
- **`TransferReceipt`** (REQ-002)
  - `tx_id: str` — Unique non-empty transaction idempotency key.
  - `sender_balance_cents: int` — Sender's exact post-transfer integer cent balance.
  - `recipient_balance_cents: int` — Recipient's exact post-transfer integer cent balance.
  - `amount_cents: int` — Exact positive integer cents transferred.

---

## 3. Database Schema & Constraints

Initialized idempotently by `init_ledger_schema(conn: sqlite3.Connection) -> None` (REQ-003, REQ-004).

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
    CHECK (sender_id != recipient_id),
    FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
);
```

### Schema Design Rationale

- **Defense in Depth:** Database `PRIMARY KEY`, `NOT NULL`, `CHECK`, and `FOREIGN KEY` constraints enforce invariants at the storage layer in addition to Python-level pre-validation.
- **Idempotency:** `CREATE TABLE IF NOT EXISTS` guarantees repeated calls to `init_ledger_schema(conn)` succeed without dropping or modifying existing rows.
- **Foreign Key Enforcement:** `init_ledger_schema` executes `PRAGMA foreign_keys = ON;` on the connection so referential integrity is active at runtime.
- **Exact Integer Storage:** SQLite `INTEGER` affinity aligns with Python `int` cents; no `REAL` or floating-point columns exist.

---

## 4. Public Repository API (`src/ledger_store/repository.py`)

### Exact Function Signatures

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

### Internal Validation Helpers

To avoid duplicated checks and guarantee consistent `ValueError` messages (Article V & Article VI), `repository.py` defines two private pure validation helpers:

1. `_validate_non_empty_id(value: str, field_name: str) -> str`
   - Checks `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` otherwise.
   - Returns `value` unmodified (preserving exact identifier characters, including safe handling of quotes/SQL characters via parameterized queries).

2. `_validate_exact_int(value: int, field_name: str, *, min_value: int) -> int`
   - Explicitly rejects `bool` and non-`int` types (`isinstance(value, bool) or not isinstance(value, int)`), because `bool` is a subclass of `int` in Python and `float` is forbidden by Article III.
   - Raises `ValueError(f"{field_name} must be an exact integer")` on type violation.
   - Checks `value < min_value` and raises `ValueError(f"{field_name} must be >= {min_value}")` on range violation.
   - Returns `value`.

---

## 5. Algorithms & Transaction Flow

### 5.1 `init_ledger_schema(conn: sqlite3.Connection) -> None`

1. Execute `PRAGMA foreign_keys = ON`.
2. Execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)` inside `with conn:` (transactional commit).
3. Return `None`.

### 5.2 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`

1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")` (REQ-006).
2. Validate `initial_cents` via `_validate_exact_int(initial_cents, "initial_cents", min_value=0)` (REQ-007).
3. Within `with conn:` execute parameterized insert (REQ-005, REQ-019):
   ```sql
   INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
   ```
   with parameters `(account_id, initial_cents)`.
4. Catch `sqlite3.IntegrityError` (e.g., primary key conflict on duplicate `account_id`) and raise `ValueError(f"Account already exists: {account_id!r}") from exc` (REQ-008). Because the `with conn:` context manager rolls back on exception, no mutation occurs.
5. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 5.3 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`

1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")` (REQ-010).
2. Execute parameterized query (REQ-009, REQ-019):
   ```sql
   SELECT account_id, balance_cents FROM accounts WHERE account_id = ?
   ```
   with `(account_id,)`.
3. Fetch one row (`cursor.fetchone()`).
4. If `row is None`, raise `ValueError(f"Account not found: {account_id!r}")` (REQ-010).
5. Return `AccountRecord(account_id=row[0], balance_cents=int(row[1]))`.

### 5.4 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`

1. **Input Pre-Validation (no DB writes yet):**
   - `_validate_non_empty_id(tx_id, "tx_id")` (REQ-013)
   - `_validate_non_empty_id(sender_id, "sender_id")` (REQ-013)
   - `_validate_non_empty_id(recipient_id, "recipient_id")` (REQ-013)
   - `_validate_exact_int(amount_cents, "amount_cents", min_value=1)` (REQ-014)
   - If `sender_id == recipient_id`, raise `ValueError("sender_id and recipient_id must be distinct")` (REQ-015).
2. **Atomic Transaction Execution:**
   - Use explicit transaction control (`with conn:` or `SAVEPOINT` if `conn.in_transaction` is already active, ensuring clean rollback on any error without leaking partial state). Using `with conn:` on a standard SQLite connection automatically begins a transaction on DML and rolls back on any raised exception; to also guard read-then-write atomicity across concurrent connections, execute `BEGIN IMMEDIATE` when not already in a transaction (or manage a `try ... conn.commit() except Exception: conn.rollback(); raise` block).
   - Concrete transaction strategy for `sqlite3.Connection` (compatible with default `isolation_level=""` and `isolation_level=None`):
     - Start an atomic scope using a `SAVEPOINT ledger_transfer` (or `BEGIN IMMEDIATE` if `not conn.in_transaction` and `conn.isolation_level is None`). Specifically:
       - Using `SAVEPOINT` works cleanly regardless of `conn.isolation_level` and whether the caller already opened a transaction: however, to ensure committed durability on a default Python `sqlite3.Connection` (where `conn.commit()` must be called to persist the outer transaction), the cleanest approach is:
         1. Perform all reads and writes inside a `try:` block after starting/participating in a transaction.
         2. Step A — Check duplicate `tx_id` (fast-fail before modifying balances) or rely on `INSERT INTO transfers` unique constraint first:
            - Query `SELECT account_id, balance_cents FROM accounts WHERE account_id IN (?, ?)` with `(sender_id, recipient_id)`.
            - Map results into `balances: dict[str, int]`.
            - If `sender_id not in balances`, raise `ValueError(f"Sender account not found: {sender_id!r}")` (REQ-016).
            - If `recipient_id not in balances`, raise `ValueError(f"Recipient account not found: {recipient_id!r}")` (REQ-016).
         3. Step B — Verify sufficient funds:
            - `sender_balance = balances[sender_id]`
            - `recipient_balance = balances[recipient_id]`
            - If `sender_balance < amount_cents`, raise `ValueError("Insufficient funds for transfer")` (REQ-018).
         4. Step C — Compute exact post-transfer integer balances (REQ-012):
            - `new_sender_balance = sender_balance - amount_cents`
            - `new_recipient_balance = recipient_balance + amount_cents`
            - Conservation invariant holds identically: `new_sender_balance + new_recipient_balance == sender_balance + recipient_balance`.
         5. Step D — Insert transfer record (enforces unique `tx_id` atomically, REQ-017):
            ```sql
            INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents)
            VALUES (?, ?, ?, ?)
            ```
            Catch `sqlite3.IntegrityError` -> roll back and raise `ValueError(f"Duplicate transfer tx_id: {tx_id!r}") from exc`.
         6. Step E — Debit sender and credit recipient with parameterized updates (REQ-011, REQ-019):
            ```sql
            UPDATE accounts SET balance_cents = ? WHERE account_id = ?
            ```
            executed for `(new_sender_balance, sender_id)` and `(new_recipient_balance, recipient_id)`.
         7. Step F — Commit the transaction (`conn.commit()`).
         8. On any exception raised in Steps A–F, execute `conn.rollback()` before propagating the exception, guaranteeing zero partial mutations (REQ-016, REQ-017, REQ-018).
3. **Return Value:**
   - Return:
     ```python
     TransferReceipt(
         tx_id=tx_id,
         sender_balance_cents=new_sender_balance,
         recipient_balance_cents=new_recipient_balance,
         amount_cents=amount_cents,
     )
     ```

---

## 6. Error-Handling Matrix

| Condition | Function(s) | Exception Raised | Database Effect |
|---|---|---|---|
| Unexpected extra field in model | `AccountRecord`, `TransferReceipt` | `pydantic.ValidationError` | N/A |
| Empty/whitespace `account_id`, `tx_id`, `sender_id`, `recipient_id` | `create_account`, `get_account`, `transfer_cents` | `ValueError` | No mutation |
| `initial_cents < 0` or non-`int` (`float`, `bool`, `str`) | `create_account` | `ValueError` | No mutation |
| Duplicate `account_id` | `create_account` | `ValueError` | Existing row unchanged |
| Unknown `account_id` | `get_account` | `ValueError` | No mutation |
| `amount_cents <= 0` or non-`int` (`float`, `bool`, `str`) | `transfer_cents` | `ValueError` | No mutation |
| `sender_id == recipient_id` | `transfer_cents` | `ValueError` | No mutation |
| Unknown `sender_id` or `recipient_id` | `transfer_cents` | `ValueError` | Rolled back, no mutation |
| Duplicate `tx_id` | `transfer_cents` | `ValueError` | Rolled back, no mutation |
| `amount_cents > sender.balance_cents` (overdraft) | `transfer_cents` | `ValueError` | Rolled back, no mutation |
| SQL injection payload in string arguments | All repository functions | Handled safely as literal string data | No syntax error or injection |

No `except Exception: pass` blocks are permitted anywhere in the package (Article V).

---

## 7. Security & Constitutional Verification

- **Article I (Specification Primacy):** Exact module paths (`src/ledger_store/contracts.py`, `src/ledger_store/repository.py`), model names (`AccountRecord`, `TransferReceipt`), field names, and function signatures are preserved verbatim.
- **Article II (Type Safety):** Full Python 3.14 type annotations on all public and private functions; Pydantic v2 `BaseModel` contracts.
- **Article III (Exact Financial Arithmetic):** Strict `int`-only validation rejecting `bool` and `float`; pure integer addition/subtraction ensures `old_sender + old_recipient == new_sender + new_recipient`.
- **Article IV (Security & Input Containment):** 100% parameterized SQL (`?` placeholders); zero f-strings or string concatenation in SQL; `ConfigDict(extra="forbid")` on all Pydantic models.
- **Article V (Fault Handling):** Descriptive `ValueError` exceptions on all invalid inputs and constraint violations; explicit `conn.rollback()` on failure.
- **Article VI (Cohesion):** Data models isolated in `contracts.py`; persistence and transaction logic isolated in `repository.py`.
- **Article VII (Verification):** Comprehensive `pytest` suite in `tests/test_ledger_store.py` covering:
  - Contract construction and `extra="forbid"` rejection
  - Idempotent `init_ledger_schema` (preserving existing data across repeated calls)
  - `create_account` (positive balance, zero balance, empty/whitespace ID, negative balance, `float`/`bool` rejection, duplicate ID)
  - `get_account` (existing account, empty ID, unknown ID)
  - `transfer_cents` (valid transfer, exact cent conservation, zero/negative/`float`/`bool` amount, empty IDs, self-transfer, unknown sender, unknown recipient, overdraft rollback, duplicate `tx_id` rollback)
  - Parameterized SQL injection safety (e.g., `"a' OR '1'='1"`)
