# Design Document: `ledger_store` SQLite Ledger Package

## 1. Architecture Overview

`ledger_store` is a Python 3.14 SQLite-backed ledger package structured around two cohesive modules and a `pytest` verification suite:

- `src/ledger_store/contracts.py`: Defines immutable/validated Pydantic v2 `BaseModel` data contracts (`AccountRecord`, `TransferReceipt`) with strict integer and field validation.
- `src/ledger_store/repository.py`: Implements SQLite schema initialization, account creation, account lookup, and atomic cent-transfer operations using parameterized SQL (`?`) and exact `int` arithmetic.
- `tests/test_ledger_store.py`: Unit and integration tests covering all functional requirements (REQ-1 through REQ-9) and acceptance scenarios.

### Architectural Principles
1. **Specification Primacy (Article I):** All module paths, class names, field names, and function signatures match `spec.md` verbatim.
2. **Exact Integer Arithmetic (Article III):** All monetary quantities (`balance_cents`, `initial_cents`, `amount_cents`, `sender_balance_cents`, `recipient_balance_cents`) use Python `int`. `bool` and `float` values are explicitly rejected.
3. **SQL Injection Containment (Article IV):** Every SQL statement in `repository.py` uses `?` placeholders; no string formatting or interpolation of user inputs into SQL.
4. **Strict Input & Model Validation (Articles IV & V):** Unexpected JSON/model fields are rejected (`extra="forbid"`), and invalid arguments raise descriptive `ValueError` exceptions without swallowing errors.

---

## 2. Module & Type Definitions

### 2.1 `src/ledger_store/contracts.py`

```python
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, StrictInt, field_validator


def _reject_empty_str(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


class AccountRecord(BaseModel):
    """Typed representation of a persisted ledger account."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str
    balance_cents: StrictInt

    @field_validator("account_id")
    @classmethod
    def _validate_account_id(cls, value: str) -> str:
        return _reject_empty_str(value, "account_id")

    @field_validator("balance_cents")
    @classmethod
    def _validate_balance_cents(cls, value: int) -> int:
        if value < 0:
            raise ValueError("balance_cents must be >= 0")
        return value


class TransferReceipt(BaseModel):
    """Typed receipt returned after an atomic cent transfer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str
    sender_balance_cents: StrictInt
    recipient_balance_cents: StrictInt
    amount_cents: StrictInt

    @field_validator("tx_id")
    @classmethod
    def _validate_tx_id(cls, value: str) -> str:
        return _reject_empty_str(value, "tx_id")

    @field_validator("sender_balance_cents", "recipient_balance_cents")
    @classmethod
    def _validate_balances(cls, value: int) -> int:
        if value < 0:
            raise ValueError("account balance_cents must be >= 0")
        return value

    @field_validator("amount_cents")
    @classmethod
    def _validate_amount_cents(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("amount_cents must be > 0")
        return value
```

**Design Notes for `contracts.py`:**
- `ConfigDict(extra="forbid", strict=True)` ensures unexpected fields are rejected and `float`/`bool` values are not silently coerced into `int` (`StrictInt` in Pydantic v2 rejects `bool` and `float`).

---

### 2.2 `src/ledger_store/repository.py`

#### Public Function Signatures

```python
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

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

#### Internal Validation & Transaction Helpers

1. `_validate_identifier(value: str, field_name: str) -> str`
   - Checks `isinstance(value, str)` and `bool(value.strip())`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` on failure.
2. `_validate_exact_int(value: int, field_name: str) -> int`
   - Checks `isinstance(value, int) and not isinstance(value, bool)` (since `bool` is a subclass of `int` in Python).
   - Raises `ValueError(f"{field_name} must be an exact int")` on failure (catches `float`, `str`, `bool`, `None`).
3. `@contextmanager def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]`
   - Ensures atomicity regardless of whether the caller opened `conn` with default `isolation_level` or `isolation_level=None` (autocommit):
     - Uses `SAVEPOINT ledger_op` when `conn.in_transaction` is `True`, or `BEGIN IMMEDIATE` when not in a transaction.
     - On normal exit: `RELEASE SAVEPOINT ledger_op` (or `COMMIT`).
     - On any exception: `ROLLBACK TO SAVEPOINT ledger_op` + `RELEASE SAVEPOINT ledger_op` (or `ROLLBACK`), then re-raises the exception.

---

## 3. SQLite Database Schema

`init_ledger_schema(conn)` enables foreign key enforcement (`PRAGMA foreign_keys = ON;`) and executes idempotent DDL:

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(account_id)) > 0),
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(tx_id)) > 0),
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    CHECK (sender_id <> recipient_id)
);
```

- Both tables use `INTEGER` columns for cent amounts and enforce non-negative balances (`balance_cents >= 0`), positive transfer amounts (`amount_cents > 0`), unique `account_id` / `tx_id` primary keys, and `sender_id <> recipient_id`.
- `init_ledger_schema` commits the DDL if `conn.in_transaction` is active (or runs within `_atomic_transaction(conn)`), making repeated calls completely idempotent.

---

## 4. Algorithms & Control Flow

### 4.1 `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Validate `conn` is a `sqlite3.Connection` (raise `ValueError` otherwise).
2. Execute `PRAGMA foreign_keys = ON;`.
3. Execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)` inside `_atomic_transaction(conn)`.

### 4.2 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id = _validate_identifier(account_id, "account_id")`.
2. Validate `initial_cents = _validate_exact_int(initial_cents, "initial_cents")`; if `initial_cents < 0`, raise `ValueError("initial_cents must be >= 0")`.
3. Inside `_atomic_transaction(conn)`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)`.
   - Catch `sqlite3.IntegrityError as exc` and raise `ValueError(f"Account '{account_id}' already exists") from exc`.
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 4.3 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id = _validate_identifier(account_id, "account_id")`.
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)`.
3. Fetch one row (`fetchone()`).
   - If `row is None`, raise `ValueError(f"Account '{account_id}' not found")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

### 4.4 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. Validate inputs before touching the database:
   - `tx_id = _validate_identifier(tx_id, "tx_id")`
   - `sender_id = _validate_identifier(sender_id, "sender_id")`
   - `recipient_id = _validate_identifier(recipient_id, "recipient_id")`
   - If `sender_id == recipient_id`, raise `ValueError("Self-transfers are not permitted")`.
   - `amount_cents = _validate_exact_int(amount_cents, "amount_cents")`; if `amount_cents <= 0`, raise `ValueError("amount_cents must be > 0")`.
2. Inside `_atomic_transaction(conn)`:
   - **Fetch sender & recipient balances:**
     - Query `SELECT balance_cents FROM accounts WHERE account_id = ?` for `sender_id`; if missing, raise `ValueError(f"Sender account '{sender_id}' not found")`.
     - Query `SELECT balance_cents FROM accounts WHERE account_id = ?` for `recipient_id`; if missing, raise `ValueError(f"Recipient account '{recipient_id}' not found")`.
   - **Check overdraft:**
     - If `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds in '{sender_id}': balance {sender_balance} < amount {amount_cents}")`.
   - **Compute exact integer balances:**
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
   - **Record transfer (enforces unique `tx_id`):**
     - Execute `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     - Catch `sqlite3.IntegrityError as exc` and raise `ValueError(f"Duplicate or invalid transfer '{tx_id}'") from exc`.
   - **Apply debit & credit:**
     - Execute `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` for `(new_sender_balance, sender_id)`.
     - Execute `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` for `(new_recipient_balance, recipient_id)`.
3. Return:
   ```python
   TransferReceipt(
       tx_id=tx_id,
       sender_balance_cents=new_sender_balance,
       recipient_balance_cents=new_recipient_balance,
       amount_cents=amount_cents,
   )
   ```

**Conservation & Atomicity Guarantee:**
- Because `new_sender_balance + new_recipient_balance == (sender_balance - amount_cents) + (recipient_balance + amount_cents) == sender_balance + recipient_balance` using exact Python `int` arithmetic, total cents in the ledger are strictly conserved.
- Any `ValueError` or `sqlite3.Error` raised inside `_atomic_transaction(conn)` rolls back all SQLite changes (`INSERT INTO transfers` and `UPDATE accounts`), guaranteeing zero partial mutations.

---

## 5. Error Handling Matrix

| Operation | Invalid Condition | Exception & Behavior |
|---|---|---|
| `create_account` | Empty/whitespace `account_id` | `ValueError`, no DB write |
| `create_account` | `initial_cents < 0` or non-`int` (`bool`/`float`) | `ValueError`, no DB write |
| `create_account` | Duplicate `account_id` | `ValueError` (from `IntegrityError`), rolled back |
| `get_account` | Empty/whitespace or unknown `account_id` | `ValueError` |
| `transfer_cents` | Empty/whitespace `tx_id`, `sender_id`, or `recipient_id` | `ValueError`, no DB write |
| `transfer_cents` | `sender_id == recipient_id` | `ValueError`, no DB write |
| `transfer_cents` | `amount_cents <= 0` or non-`int` (`bool`/`float`) | `ValueError`, no DB write |
| `transfer_cents` | Unknown `sender_id` or `recipient_id` | `ValueError`, rolled back |
| `transfer_cents` | `amount_cents > sender_balance` (overdraft) | `ValueError`, rolled back |
| `transfer_cents` | Duplicate `tx_id` | `ValueError` (from `IntegrityError`), rolled back |
| `AccountRecord` / `TransferReceipt` | Unexpected JSON/init fields, `float`, `bool`, negative balance, non-positive amount | `pydantic.ValidationError` (subclass of `ValueError`) |

---

## 6. Verification Plan (`tests/test_ledger_store.py`)

Unit tests using `pytest` and in-memory `sqlite3.connect(":memory:")` connections will verify:
1. **Idempotent Schema Initialization (REQ-1):** Calling `init_ledger_schema(conn)` twice succeeds and creates `accounts` and `transfers` tables.
2. **Account Creation & Retrieval (REQ-3, REQ-5):** Valid creation (including `0` cents) and `get_account` return matching `AccountRecord` instances.
3. **Account Validation & Duplicates (REQ-4, REQ-6):** Empty/whitespace `account_id`, negative `initial_cents`, `float`/`bool` inputs, duplicate `account_id`, and unknown `account_id` all raise `ValueError` without mutating existing rows.
4. **Atomic Transfers & Conservation (REQ-7, REQ-9):** Valid `transfer_cents` updates sender and recipient balances atomically, returns accurate `TransferReceipt`, and conserves total cents.
5. **Transfer Failure & Rollback (REQ-8):** Non-positive `amount_cents`, `float`/`bool` amounts, empty `tx_id`, self-transfer, unknown sender/recipient, duplicate `tx_id`, and overdraft (`amount_cents > sender_balance`) all raise `ValueError` with zero partial mutations.
6. **Pydantic Contract Strictness (Article II & IV):** `AccountRecord` and `TransferReceipt` reject extra fields and `float`/`bool` cent values.
