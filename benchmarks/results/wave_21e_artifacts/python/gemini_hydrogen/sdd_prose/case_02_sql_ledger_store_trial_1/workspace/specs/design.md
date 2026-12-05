# Design Document: SQLite Ledger Store (`ledger_store`)

## 1. Architecture Overview

The `ledger_store` package implements a type-safe, transactional financial ledger backed by SQLite. It separates data contracts from persistence and transaction logic across two modules:

- `src/ledger_store/contracts.py`: Defines immutable-friendly Pydantic v2 data models (`AccountRecord`, `TransferReceipt`) representing ledger entities and transfer outcomes.
- `src/ledger_store/repository.py`: Implements schema initialization, account lifecycle operations, and atomic cent-level transfers using `sqlite3` with parameterized SQL (`?`), strict input validation, exact `int` arithmetic, and explicit transaction rollback on failure.
- `tests/test_ledger_store.py`: `pytest` test suite verifying schema idempotency, account CRUD, atomic transfers, conservation of cents, overdraft protection, duplicate transaction rejection, and SQL/type safety.

### Package Layout

```
src/
  ledger_store/
    __init__.py
    contracts.py
    repository.py
tests/
  test_ledger_store.py
```

---

## 2. Public Data Models & Function Signatures

### 2.1 `src/ledger_store/contracts.py`

Target Python 3.14 with explicit type annotations and `pydantic.BaseModel`:

```python
from pydantic import BaseModel


class AccountRecord(BaseModel):
    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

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

---

## 3. Database Schema Design

`init_ledger_schema(conn)` executes DDL statements idempotently using `CREATE TABLE IF NOT EXISTS`:

### 3.1 `accounts` Table

```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);
```

- `account_id`: Unique non-empty string identifier (`PRIMARY KEY`).
- `balance_cents`: Exact integer balance in cents, constrained at the database level to be non-negative (`CHECK (balance_cents >= 0)`).

### 3.2 `transfers` Table

```sql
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

- `tx_id`: Unique transaction identifier (`PRIMARY KEY`) preventing duplicate transfer execution.
- `sender_id`, `recipient_id`: Foreign keys referencing `accounts(account_id)` with `CHECK (sender_id != recipient_id)`.
- `amount_cents`: Strictly positive integer cent amount (`CHECK (amount_cents > 0)`).

`init_ledger_schema(conn)` commits the DDL changes via `conn.commit()` so schema state is immediately persisted.

---

## 4. Internal Helpers & Validation Rules

To keep repository functions cohesive and avoid duplicated validation logic (Article VI), `repository.py` defines small private helpers:

1. `_validate_non_empty_id(value: str, field_name: str) -> str`
   - Checks `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` on failure.
   - Returns `value` unchanged (preserving exact caller-supplied ID when non-whitespace).

2. `_validate_exact_int(value: int, field_name: str) -> int`
   - Checks `isinstance(value, int) and not isinstance(value, bool)` (since `bool` is a subclass of `int` in Python, and `float` must be rejected per Article III).
   - Raises `ValueError(f"{field_name} must be an exact integer")` if invalid.
   - Returns `value`.

---

## 5. Algorithms & Transaction Behavior

### 5.1 `init_ledger_schema(conn: sqlite3.Connection) -> None`

1. Execute `PRAGMA foreign_keys = ON;` on `conn` (or within connection setup) and run `CREATE TABLE IF NOT EXISTS accounts ...` and `CREATE TABLE IF NOT EXISTS transfers ...`.
2. Call `conn.commit()`.

### 5.2 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`

1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")`.
2. Validate `initial_cents` via `_validate_exact_int(initial_cents, "initial_cents")` and verify `initial_cents >= 0`; otherwise raise `ValueError("initial_cents must be >= 0")`.
3. Execute parameterized insert:
   ```sql
   INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
   ```
   with `(account_id, initial_cents)`.
4. Catch `sqlite3.IntegrityError` (e.g., duplicate `account_id`), roll back (`conn.rollback()`), and raise `ValueError(f"Account '{account_id}' already exists")`.
5. Commit the transaction (`conn.commit()`) and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 5.3 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`

1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")`.
2. Execute parameterized query:
   ```sql
   SELECT account_id, balance_cents FROM accounts WHERE account_id = ?
   ```
   with `(account_id,)`.
3. If `fetchone()` returns `None`, raise `ValueError(f"Account '{account_id}' does not exist")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=int(row[1]))`.

### 5.4 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`

1. **Input Validation (pre-transaction):**
   - Validate `tx_id`, `sender_id`, and `recipient_id` using `_validate_non_empty_id`.
   - Reject self-transfers: if `sender_id == recipient_id`, raise `ValueError("sender_id and recipient_id must be distinct")`.
   - Validate `amount_cents` via `_validate_exact_int` and ensure `amount_cents > 0`; otherwise raise `ValueError("amount_cents must be > 0")`.

2. **Atomic Transaction Execution:**
   - Begin an immediate write transaction (`conn.execute("BEGIN IMMEDIATE")`) if not already in a transaction, or manage explicit `try / except` with `conn.commit()` on success and `conn.rollback()` on any error.
   - Check for duplicate `tx_id` (or rely on `INSERT INTO transfers` primary key constraint before/with balance updates):
     ```sql
     SELECT 1 FROM transfers WHERE tx_id = ?
     ```
     If found, raise `ValueError(f"Transfer '{tx_id}' already exists")`.
   - Fetch sender balance:
     ```sql
     SELECT balance_cents FROM accounts WHERE account_id = ?
     ```
     If `None`, raise `ValueError(f"Sender account '{sender_id}' does not exist")`.
   - Fetch recipient balance:
     ```sql
     SELECT balance_cents FROM accounts WHERE account_id = ?
     ```
     If `None`, raise `ValueError(f"Recipient account '{recipient_id}' does not exist")`.
   - Overdraft check using exact integer comparison:
     If `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds in account '{sender_id}'")`.
   - Compute new balances using exact `int` arithmetic:
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
     (Conservation invariant: `new_sender_balance + new_recipient_balance == sender_balance + recipient_balance`.)
   - Persist updates using parameterized SQL:
     - `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` for `(new_sender_balance, sender_id)`
     - `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` for `(new_recipient_balance, recipient_id)`
     - `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` for `(tx_id, sender_id, recipient_id, amount_cents)`
   - Commit transaction (`conn.commit()`).
   - If any `sqlite3.Error` or `ValueError` occurs during the transaction block, execute `conn.rollback()` and re-raise `ValueError` (converting `sqlite3.IntegrityError` into a descriptive `ValueError`).

3. **Return Value:**
   - Return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.

---

## 6. Error-Handling & Security Guarantees

- **No Partial Mutations:** All balance debits, credits, and transfer log inserts execute within a single SQLite transaction. Any validation failure, missing account, overdraft, or duplicate `tx_id` triggers `conn.rollback()` before raising `ValueError`.
- **Parameterized SQL Only:** Every query and DML statement uses `?` placeholders; no string interpolation or f-strings are ever used to construct SQL.
- **Exact Integer Arithmetic:** No `float` values are accepted or produced anywhere in balance calculations; `bool` and `float` inputs for cent amounts are explicitly rejected with `ValueError`.
- **No Silent Exception Swallowing:** Exceptions are never ignored; `sqlite3.IntegrityError` is translated to a contextual `ValueError` after rollback.

---

## 7. Verification Strategy (`tests/test_ledger_store.py`)

Unit tests using `pytest` and an in-memory SQLite connection (`sqlite3.connect(":memory:")`) will cover:
1. Idempotent `init_ledger_schema` execution (calling twice without error).
2. Account creation and retrieval returning exact `AccountRecord` values.
3. Rejection of empty/whitespace `account_id`, negative `initial_cents`, non-integer (`float`/`bool`) `initial_cents`, and duplicate `account_id` with `ValueError` and unchanged DB state.
4. `get_account` raising `ValueError` on unknown or empty `account_id`.
5. Valid `transfer_cents` returning accurate `TransferReceipt` and conserving total cents across persisted accounts.
6. Atomic rejection (raising `ValueError` with zero balance mutation) for: `amount_cents <= 0`, `float`/`bool` `amount_cents`, empty `tx_id`, `sender_id == recipient_id`, unknown `sender_id`, unknown `recipient_id`, duplicate `tx_id`, and overdraft (`amount_cents > sender_balance`).
