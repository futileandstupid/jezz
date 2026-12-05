# Design Document: `ledger_store` SQLite Ledger Package

## 1. Architecture Overview

`ledger_store` is a Python 3.14 SQLite-backed financial ledger package structured around strict separation between validated domain contracts and transactional database operations.

### 1.1 Design Principles
- **Specification Primacy (Article I)**: All module paths, Pydantic models, field names, and repository function signatures match `spec.md` verbatim.
- **Exact Integer Accounting (Article III)**: Monetary values are strictly Python `int` cents. Booleans (`bool`, a subclass of `int`) and floating-point values (`float`) are explicitly rejected.
- **Defense-in-Depth Integrity (Article IV & V)**: Validation is enforced at both the Python API boundary (raising descriptive `ValueError`) and the SQLite schema layer (`CHECK`, `PRIMARY KEY`, and `FOREIGN KEY` constraints). All SQL statements use parameterized `?` placeholders.
- **Strict Atomicity**: Every write operation runs inside an explicit transaction boundary that rolls back completely on any validation error, integrity violation, or database failure, strictly conserving total ledger cents.

### 1.2 Package Layout

```text
src/
  ledger_store/
    __init__.py      # Public package exports (__all__)
    contracts.py     # Pydantic v2 domain models (AccountRecord, TransferReceipt)
    repository.py    # Schema initialization, validation helpers, and SQLite CRUD/transfer logic
tests/
  test_ledger_store.py  # pytest unit & edge-case test suite covering REQ-001 through REQ-019
```

---

## 2. Module Specifications & Public API Definitions

### 2.1 `src/ledger_store/__init__.py`
Re-exports the public contracts and repository functions so consumers can import directly from `ledger_store` or from its submodules.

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

### 2.2 `src/ledger_store/contracts.py`
Defines immutable-intent, strict-schema Pydantic v2 models rejecting unexpected keys via `ConfigDict(extra="forbid")` (REQ-017).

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

### 2.3 `src/ledger_store/repository.py`
Exposes the four public repository functions alongside focused internal helpers for input validation and atomic transaction management.

```python
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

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

`init_ledger_schema(conn: sqlite3.Connection) -> None` enables foreign key enforcement on the connection and creates the `accounts` and `transfers` tables idempotently (`CREATE TABLE IF NOT EXISTS`) (REQ-001, REQ-002).

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY CHECK (length(trim(account_id)) > 0),
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY CHECK (length(trim(tx_id)) > 0),
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    CHECK (sender_id != recipient_id)
);
```

### Schema Invariants
- `accounts.account_id` is a unique, non-empty primary key.
- `accounts.balance_cents` is a non-negative integer (`>= 0`).
- `transfers.tx_id` is a unique, non-empty primary key preventing duplicate transaction replay.
- `transfers.sender_id` and `transfers.recipient_id` reference `accounts(account_id)` and must differ (`sender_id != recipient_id`).
- `transfers.amount_cents` is strictly positive (`> 0`).

---

## 4. Algorithms & Internal Helpers

### 4.1 Input Validation Helpers
All public functions validate inputs before executing SQL statements:

1. **`_validate_identifier(value: object, field_name: str) -> str`**:
   - Verifies `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` on failure.
   - Returns `value` unchanged (preserving exact account/transaction IDs while rejecting empty or whitespace-only strings).

2. **`_validate_cents(value: object, field_name: str, *, min_value: int) -> int`**:
   - Verifies `isinstance(value, int) and not isinstance(value, bool)` so `bool`, `float`, `str`, and `None` are rejected.
   - Raises `ValueError(f"{field_name} must be an exact integer")` if type check fails.
   - Raises `ValueError(f"{field_name} must be >= {min_value}, got {value}")` if `value < min_value`.
   - Returns `value`.

### 4.2 Atomic Transaction Context Manager (`_atomic_transaction`)
To guarantee atomic commit/rollback regardless of `conn.isolation_level` (default `""`, `"DEFERRED"`, `"IMMEDIATE"`, or `None` autocommit) and whether the caller already has an open transaction:

```python
@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    if conn.in_transaction:
        savepoint = "ledger_store_tx"
        conn.execute(f"SAVEPOINT {savepoint}")
        try:
            yield
        except Exception:
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
```

- **Savepoint safety**: If a caller already opened a transaction, failure rolls back only the nested ledger operation via `ROLLBACK TO SAVEPOINT`.
- **Autocommit safety**: If `conn.isolation_level is None`, `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` still enforces full atomicity across all statements in `transfer_cents`.
- **No silent error swallowing**: Every exception triggers rollback and is re-raised.

### 4.3 `init_ledger_schema(conn)`
1. Execute `PRAGMA foreign_keys = ON`.
2. Execute `CREATE TABLE IF NOT EXISTS accounts (...)`.
3. Execute `CREATE TABLE IF NOT EXISTS transfers (...)`.
4. Call `conn.commit()` if `conn.in_transaction`.
5. Return `None`.

### 4.4 `create_account(conn, account_id, initial_cents)`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-004).
2. Validate `initial_cents` via `_validate_cents(initial_cents, "initial_cents", min_value=0)` (REQ-005).
3. Inside `_atomic_transaction(conn)`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)` (REQ-003, REQ-018).
   - Catch `sqlite3.IntegrityError` and raise `ValueError(f"Account already exists: {account_id!r}") from exc` (REQ-006).
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 4.5 `get_account(conn, account_id)`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-008).
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)` (REQ-007, REQ-018).
3. Fetch one row (`cursor.fetchone()`). If `row is None`, raise `ValueError(f"Account not found: {account_id!r}")` (REQ-008).
4. Return `AccountRecord(account_id=str(row[0]), balance_cents=int(row[1]))`.

### 4.6 `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)`
1. **Pre-transaction validation** (zero DB writes on failure):
   - Validate `tx_id`, `sender_id`, and `recipient_id` via `_validate_identifier` (REQ-012).
   - Validate `amount_cents` via `_validate_cents(amount_cents, "amount_cents", min_value=1)` (REQ-010).
   - If `sender_id == recipient_id`, raise `ValueError(f"Self-transfer is not allowed for account {sender_id!r}")` (REQ-011).
2. **Atomic execution inside `_atomic_transaction(conn)`** (REQ-009, REQ-013, REQ-014, REQ-015, REQ-016):
   - Query sender: `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(sender_id,)`.
     - If `None`, raise `ValueError(f"Sender account not found: {sender_id!r}")` (REQ-013).
   - Query recipient: `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(recipient_id,)`.
     - If `None`, raise `ValueError(f"Recipient account not found: {recipient_id!r}")` (REQ-013).
   - Convert both balances to exact `int`: `sender_balance = int(sender_row[0])`, `recipient_balance = int(recipient_row[0])`.
   - Check overdraft: if `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds in account {sender_id!r}: balance {sender_balance} < amount {amount_cents}")` (REQ-015).
   - Compute exact post-transfer balances (REQ-019):
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
   - Insert transfer record:
     `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     - Catch `sqlite3.IntegrityError` -> raise `ValueError(f"Duplicate transaction ID: {tx_id!r}") from exc` (REQ-014).
   - Debit sender:
     `UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ? AND balance_cents >= ?` with `(amount_cents, sender_id, amount_cents)`.
     - Assert `cursor.rowcount == 1`; otherwise raise `ValueError(f"Failed to debit sender account {sender_id!r}")`.
   - Credit recipient:
     `UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?` with `(amount_cents, recipient_id)`.
     - Assert `cursor.rowcount == 1`; otherwise raise `ValueError(f"Failed to credit recipient account {recipient_id!r}")`.
3. Return:
   ```python
   TransferReceipt(
       tx_id=tx_id,
       sender_balance_cents=new_sender_balance,
       recipient_balance_cents=new_recipient_balance,
       amount_cents=amount_cents,
   )
   ```

### 4.7 Conservation of Funds Invariant
For every committed transfer, `new_sender_balance + new_recipient_balance == (sender_balance - amount_cents) + (recipient_balance + amount_cents) == sender_balance + recipient_balance`. Because all arithmetic uses exact Python `int` and SQLite `INTEGER`, and failures trigger full rollback, total ledger cents across `accounts` remain strictly invariant.

---

## 5. Error-Handling Matrix

| Operation | Failure Condition | Exception Raised | Database Side Effects |
| --- | --- | --- | --- |
| `create_account` | Empty/whitespace `account_id` | `ValueError` | None |
| `create_account` | `initial_cents < 0`, `bool`, or `float` | `ValueError` | None |
| `create_account` | Duplicate `account_id` | `ValueError` | Rolled back; existing row untouched |
| `get_account` | Empty/whitespace or unknown `account_id` | `ValueError` | None (read-only) |
| `transfer_cents` | Empty/whitespace `tx_id`, `sender_id`, `recipient_id` | `ValueError` | None |
| `transfer_cents` | `amount_cents <= 0`, `bool`, or `float` | `ValueError` | None |
| `transfer_cents` | `sender_id == recipient_id` | `ValueError` | None |
| `transfer_cents` | Unknown `sender_id` or `recipient_id` | `ValueError` | Rolled back; zero mutations |
| `transfer_cents` | Duplicate `tx_id` | `ValueError` | Rolled back; balances untouched |
| `transfer_cents` | `amount_cents > sender.balance_cents` | `ValueError` | Rolled back; zero mutations |
| `transfer_cents` | Mid-transaction SQLite error (e.g., trigger/constraint) | `sqlite3.Error` / `ValueError` | Rolled back; zero partial mutations |
| `AccountRecord` / `TransferReceipt` | Unexpected/extra input fields | `pydantic.ValidationError` | N/A |

---

## 6. Verification & Testing Strategy (`tests/test_ledger_store.py`)

Unit tests use `pytest` with fresh `:memory:` SQLite connections (and a fixture initializing the schema) to verify every requirement and acceptance scenario:

1. **Schema Idempotency (REQ-001, REQ-002)**:
   - Calling `init_ledger_schema(conn)` twice succeeds and preserves existing accounts.
2. **Account Creation & Retrieval (REQ-003–REQ-008)**:
   - Create accounts with positive and zero initial balances; verify `AccountRecord` return values and `get_account` results.
   - Reject empty/whitespace `account_id`, negative `initial_cents`, `bool` (`True`/`False`), `float` (`10.0`), and duplicate `account_id` with `ValueError` without altering existing rows.
   - Reject empty or unknown `account_id` in `get_account` with `ValueError`.
3. **Atomic Transfers & Conservation (REQ-009–REQ-016, REQ-019)**:
   - Valid transfer updates both accounts, records `tx_id`, returns accurate `TransferReceipt`, and preserves total ledger sum.
   - Reject `amount_cents == 0`, negative amounts, `bool`, and `float` with `ValueError`.
   - Reject self-transfer (`sender_id == recipient_id`) with `ValueError`.
   - Reject empty/whitespace `tx_id`, `sender_id`, or `recipient_id` with `ValueError`.
   - Reject unknown sender or unknown recipient with `ValueError` and verify zero partial mutations.
   - Reject duplicate `tx_id` with `ValueError` and verify balances remain unchanged.
   - Reject overdraft (`amount_cents > sender_balance`) with `ValueError` and verify zero mutations.
   - Simulate mid-transaction database failure (e.g., via a SQLite `BEFORE UPDATE` trigger that `RAISE(ABORT, ...)` on recipient credit) to prove full rollback of both the `transfers` insert and the sender debit (REQ-016).
4. **Security & Contract Strictness (REQ-017, REQ-018)**:
   - Verify `AccountRecord.model_validate` and `TransferReceipt.model_validate` raise `ValidationError` on extra fields.
   - Verify SQL injection payloads (e.g., `"acct_alice' OR '1'='1"`) in `get_account`, `create_account`, and `transfer_cents` are treated as literal parameters and cannot leak or corrupt rows.
