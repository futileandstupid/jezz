# Design Document: `ledger_store` SQLite Ledger Package

## 1. Architecture Overview

The `ledger_store` package implements an atomic, SQLite-backed financial ledger targeting Python 3.14. All monetary amounts are represented strictly as integer cents (`int`), eliminating floating-point rounding drift. All database reads and writes use parameterized SQL (`?` placeholders) and explicit transaction boundaries to guarantee atomicity and cent conservation.

### Module Layout

- `src/ledger_store/__init__.py` — Package marker (optionally re-exporting public contracts and repository functions).
- `src/ledger_store/contracts.py` — Pydantic v2 data models (`AccountRecord`, `TransferReceipt`) defining the immutable/validated domain records.
- `src/ledger_store/repository.py` — SQLite schema DDL, input validation helpers, account lifecycle operations, and atomic transfer execution.
- `tests/test_ledger_store.py` — `pytest` test suite covering schema idempotency, account CRUD, atomic transfers, conservation invariants, and all error/edge cases.

---

## 2. Database Schema Design

`init_ledger_schema(conn)` creates two tables using `CREATE TABLE IF NOT EXISTS`:

### `accounts` Table

```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);
```

- `account_id`: Non-empty unique text identifier.
- `balance_cents`: Exact integer cent balance constrained at the database level to be non-negative.

### `transfers` Table

```sql
CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY,
    sender_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    FOREIGN KEY (sender_id) REFERENCES accounts (account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts (account_id),
    CHECK (sender_id != recipient_id)
);
```

- `tx_id`: Unique transaction identifier preventing duplicate execution / double-spends.
- `sender_id`, `recipient_id`: Foreign keys referencing `accounts(account_id)` with a database-level check preventing self-transfers.
- `amount_cents`: Strictly positive integer cent amount.

---

## 3. Public Type & Function Definitions

### `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, StrictInt


class AccountRecord(BaseModel):
    """Represents a ledger account and its exact cent balance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    account_id: str
    balance_cents: StrictInt


class TransferReceipt(BaseModel):
    """Receipt returned after a successful atomic cent transfer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tx_id: str
    sender_balance_cents: StrictInt
    recipient_balance_cents: StrictInt
    amount_cents: StrictInt
```

**Contract Notes:**
- `StrictInt` rejects `float` and `bool` values at the model boundary (preventing `True`/`False` or `1.0` from being coerced to `int`).
- `extra="forbid"` rejects unexpected JSON/keyword fields (Article IV).
- `frozen=True` ensures returned records are immutable value objects.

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

#### Internal Validation Helpers (Cohesive & DRY)

To avoid duplicated validation logic across functions:
- `_validate_non_empty_id(value: str, field_name: str) -> str`: Ensures `isinstance(value, str)` and `value.strip() != ""`, raising `ValueError(f"{field_name} must be a non-empty string")` otherwise. Returns `value` unchanged.
- `_validate_int_cents(value: int, field_name: str, *, min_value: int) -> int`: Ensures `type(value) is int` (rejecting `bool` since `isinstance(True, int)` is `True` in Python, as well as `float`) and `value >= min_value`, raising `ValueError` otherwise.

---

## 4. Algorithms & Transaction Behavior

### 4.1 `init_ledger_schema(conn: sqlite3.Connection) -> None`

1. Verify `conn` is a `sqlite3.Connection` (raise `ValueError` if not).
2. Execute `PRAGMA foreign_keys = ON;` on `conn`.
3. Execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)` inside a transaction (`with conn:`).
4. Because both statements use `IF NOT EXISTS`, repeated invocations are idempotent and preserve all existing rows.

### 4.2 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`

1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")`.
2. Validate `initial_cents` via `_validate_int_cents(initial_cents, "initial_cents", min_value=0)`.
3. Inside a transaction (`with conn:`):
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)`.
   - Catch `sqlite3.IntegrityError` (e.g., duplicate `account_id` primary key) and raise `ValueError(f"Account '{account_id}' already exists") from exc`.
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 4.3 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`

1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")`.
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)`.
3. Fetch one row (`cursor.fetchone()`). If `row is None`, raise `ValueError(f"Account '{account_id}' not found")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

### 4.4 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`

1. **Input Validation (Pre-transaction):**
   - Validate `tx_id` via `_validate_non_empty_id(tx_id, "tx_id")`.
   - Validate `sender_id` via `_validate_non_empty_id(sender_id, "sender_id")`.
   - Validate `recipient_id` via `_validate_non_empty_id(recipient_id, "recipient_id")`.
   - If `sender_id == recipient_id`, raise `ValueError("sender_id and recipient_id must be distinct")`.
   - Validate `amount_cents` via `_validate_int_cents(amount_cents, "amount_cents", min_value=1)`.

2. **Atomic Execution:**
   - Acquire an explicit transaction (`BEGIN IMMEDIATE` or `with conn:` depending on `conn.in_transaction`; using a helper or `BEGIN IMMEDIATE` when not already in a transaction ensures write-lock serialization and clean rollback on any error).
   - **Step A (Record Transfer ID first or check existence):**
     - Query sender and recipient balances:
       - `SELECT balance_cents FROM accounts WHERE account_id = ?` for `sender_id`. If missing, raise `ValueError(f"Sender account '{sender_id}' not found")`.
       - `SELECT balance_cents FROM accounts WHERE account_id = ?` for `recipient_id`. If missing, raise `ValueError(f"Recipient account '{recipient_id}' not found")`.
     - Check `sender_balance < amount_cents`: if true, raise `ValueError("Insufficient funds for transfer")`.
   - **Step B (Insert Transfer Record):**
     - Execute `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     - If `sqlite3.IntegrityError` occurs (duplicate `tx_id`), roll back and raise `ValueError(f"Duplicate transaction id '{tx_id}'") from exc`.
   - **Step C (Update Balances Atomically):**
     - Compute exact integer new balances:
       - `new_sender_balance = sender_balance - amount_cents`
       - `new_recipient_balance = recipient_balance + amount_cents`
     - Execute `UPDATE accounts SET balance_cents = ? WHERE account_id = ? AND balance_cents >= ?` with `(new_sender_balance, sender_id, amount_cents)` and verify `cursor.rowcount == 1`.
     - Execute `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_recipient_balance, recipient_id)` and verify `cursor.rowcount == 1`.
   - **Step D (Commit / Rollback):**
     - On any exception (`ValueError`, `sqlite3.Error`), execute `conn.rollback()` so zero partial mutations persist and total cents across all accounts remain strictly conserved.
     - On success, `conn.commit()` and return:
       ```python
       TransferReceipt(
           tx_id=tx_id,
           sender_balance_cents=new_sender_balance,
           recipient_balance_cents=new_recipient_balance,
           amount_cents=amount_cents,
       )
       ```

---

## 5. Error-Handling Behavior Matrix

| Condition | Exception Raised | Database Side Effect |
| :--- | :--- | :--- |
| Empty/whitespace `account_id` or `tx_id` | `ValueError` | None |
| Non-`int` (`float`, `bool`) cent amount | `ValueError` | None |
| `initial_cents < 0` in `create_account` | `ValueError` | None |
| Duplicate `account_id` in `create_account` | `ValueError` | None (existing account unchanged) |
| Unknown `account_id` in `get_account` | `ValueError` | None |
| `amount_cents <= 0` in `transfer_cents` | `ValueError` | None |
| `sender_id == recipient_id` | `ValueError` | None |
| Missing `sender_id` or `recipient_id` | `ValueError` | None (rolled back) |
| Duplicate `tx_id` in `transfer_cents` | `ValueError` | None (rolled back) |
| `sender_balance < amount_cents` (overdraft) | `ValueError` | None (rolled back) |
| Mid-transfer `sqlite3.Error` | `sqlite3.Error` / `ValueError` | Full rollback; total cents conserved |

---

## 6. Verification Strategy (`tests/test_ledger_store.py`)

Unit tests using `pytest` with an in-memory `sqlite3.connect(":memory:")` fixture (and/or `tmp_path` file-backed SQLite fixture):
1. **Schema Idempotency:** Call `init_ledger_schema` twice; confirm existing rows survive.
2. **Account Creation & Retrieval:** Create zero-balance and positive-balance accounts; verify `AccountRecord` fields and `get_account` parity.
3. **Account Validation Errors:** Empty/whitespace `account_id`, negative `initial_cents`, `bool`/`float` `initial_cents`, duplicate `account_id`, unknown `get_account`.
4. **Atomic Transfer & Conservation:** Verify `TransferReceipt`, updated sender/recipient balances, and constant sum of all account balances.
5. **Transfer Failure Modes:** Non-positive `amount_cents` (`0`, `-50`), self-transfer, missing sender, missing recipient, duplicate `tx_id`, overdraft (`balance + 1`), and simulated mid-transfer SQL failure verifying full rollback and cent conservation.
