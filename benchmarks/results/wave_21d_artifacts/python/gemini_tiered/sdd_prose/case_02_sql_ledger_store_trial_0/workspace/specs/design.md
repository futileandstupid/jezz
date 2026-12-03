# Design: SQLite Ledger Store (`ledger_store`)

## 1. Architecture Overview

The `ledger_store` package is a minimal, deterministic, Python 3.14 SQLite-backed financial ledger organized into two focused runtime modules and a public package facade:

```
src/ledger_store/
├── __init__.py      # Public API re-exports
├── contracts.py     # Pydantic v2 data models (AccountRecord, TransferReceipt)
└── repository.py    # Schema initialization, validation helpers, parameterized SQLite operations
tests/
└── test_ledger_store.py  # Comprehensive pytest suite covering REQ-001 through REQ-021
```

### Design Principles
- **Specification Primacy**: All module paths, model names, field names, and function signatures match `spec.md` verbatim.
- **Exact Integer Arithmetic**: Monetary values are strictly Python `int` cents (`bool` and `float` are explicitly rejected). No floating-point operations exist anywhere in the package.
- **Strict Parameterized SQL**: Every SQL query and DML statement in `repository.py` uses SQLite `?` positional placeholders; user input is never interpolated into SQL strings.
- **Atomic Transactions**: Multi-step mutations execute within a SQLite `SAVEPOINT` transaction boundary so any validation failure, constraint violation, or runtime error rolls back all partial changes.
- **Fail-Fast Validation**: Input validation runs prior to database mutations and raises descriptive `ValueError` exceptions without swallowing errors.

---

## 2. Module Specifications & Public Interfaces

### 2.1 `src/ledger_store/__init__.py`
Re-exports the public contract models and repository functions:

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

### 2.2 `src/ledger_store/contracts.py`
Defines the immutable/strictly-validated Pydantic v2 data contracts. Both models set `ConfigDict(extra="forbid")` to reject unexpected fields and include a `mode="before"` validator on cent fields to enforce `REQ-003` (rejecting `bool` and non-`int` values such as `float` or numeric `str`):

```python
from typing import Any
from pydantic import BaseModel, ConfigDict, field_validator


def _require_exact_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Monetary cent values must be exact integers (not bool or float)")
    return value


class AccountRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int

    @field_validator("balance_cents", mode="before")
    @classmethod
    def _validate_balance_cents(cls, value: Any) -> int:
        return _require_exact_int(value)


class TransferReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int

    @field_validator(
        "sender_balance_cents",
        "recipient_balance_cents",
        "amount_cents",
        mode="before",
    )
    @classmethod
    def _validate_cent_fields(cls, value: Any) -> int:
        return _require_exact_int(value)
```

### 2.3 `src/ledger_store/repository.py`
Public function signatures:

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

Internal private validation helpers in `repository.py`:
- `_validate_identifier(value: str, field_name: str) -> str`: Verifies `isinstance(value, str)` and `value.strip() != ""`. Preserves the exact original string value (no stripping of valid identifiers) so literal payloads are stored and queried faithfully. Raises `ValueError(f"{field_name} must be a non-empty string")` on failure.
- `_validate_cents(value: int, field_name: str, *, allow_zero: bool) -> int`: Verifies `not isinstance(value, bool) and isinstance(value, int)`. If `allow_zero` is `True`, enforces `value >= 0`; otherwise enforces `value > 0`. Raises descriptive `ValueError` on failure.

---

## 3. SQLite Database Schema

`init_ledger_schema(conn)` enables foreign key enforcement and executes idempotent DDL statements:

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
    CHECK (sender_id != recipient_id)
);
```

### Schema Invariants
- `accounts.account_id` is `PRIMARY KEY`, enforcing uniqueness at the database layer.
- `accounts.balance_cents >= 0` prevents negative balances even if a direct SQL mutation is attempted.
- `transfers.tx_id` is `PRIMARY KEY`, enforcing global transaction idempotency/uniqueness.
- `transfers.amount_cents > 0` and `sender_id != recipient_id` enforce core transfer invariants at the storage layer in addition to Python-level validation.
- Calling `init_ledger_schema(conn)` repeatedly is a safe no-op (`CREATE TABLE IF NOT EXISTS`) that preserves all existing rows.

---

## 4. Algorithms & Control Flow

### 4.1 `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Execute `PRAGMA foreign_keys = ON`.
2. Execute `CREATE TABLE IF NOT EXISTS accounts (...)`.
3. Execute `CREATE TABLE IF NOT EXISTS transfers (...)`.
4. Commit the connection (`conn.commit()`) so schema creation is immediately durable.

### 4.2 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")`.
2. Validate `initial_cents` via `_validate_cents(initial_cents, "initial_cents", allow_zero=True)`.
3. Track `started_tx = not conn.in_transaction` and start `SAVEPOINT ledger_create_account`.
4. Execute parameterized insert:
   ```sql
   INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
   ```
5. On `sqlite3.IntegrityError`: roll back to and release savepoint (and `conn.rollback()` if `started_tx and conn.in_transaction`), then raise `ValueError(f"Account already exists: {account_id}") from exc`.
6. On any other `Exception`: roll back to and release savepoint (and `conn.rollback()` if `started_tx and conn.in_transaction`), then re-raise.
7. Release `SAVEPOINT ledger_create_account` (and `conn.commit()` if `started_tx and conn.in_transaction`).
8. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 4.3 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")`.
2. Execute parameterized select:
   ```sql
   SELECT account_id, balance_cents FROM accounts WHERE account_id = ?
   ```
3. Fetch one row. If `row is None`, raise `ValueError(f"Account not found: {account_id}")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

### 4.4 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. **Pre-Transaction Input Validation** (zero DB interaction on invalid inputs):
   - Validate `tx_id` via `_validate_identifier(tx_id, "tx_id")`.
   - Validate `sender_id` via `_validate_identifier(sender_id, "sender_id")`.
   - Validate `recipient_id` via `_validate_identifier(recipient_id, "recipient_id")`.
   - If `sender_id == recipient_id`, raise `ValueError("Sender and recipient accounts must be distinct")`.
   - Validate `amount_cents` via `_validate_cents(amount_cents, "amount_cents", allow_zero=False)`.
2. **Atomic Transaction Execution**:
   - Record `started_tx = not conn.in_transaction`.
   - Execute `SAVEPOINT ledger_transfer`.
   - Inside a `try` block:
     a. Fetch sender balance:
        ```sql
        SELECT balance_cents FROM accounts WHERE account_id = ?
        ```
        If missing, raise `ValueError(f"Sender account not found: {sender_id}")`.
     b. Fetch recipient balance:
        ```sql
        SELECT balance_cents FROM accounts WHERE account_id = ?
        ```
        If missing, raise `ValueError(f"Recipient account not found: {recipient_id}")`.
     c. Check overdraft: if `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds in account {sender_id}: balance {sender_balance} < {amount_cents}")`.
     d. Record transfer (enforcing `tx_id` uniqueness):
        ```sql
        INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)
        ```
        If `sqlite3.IntegrityError` is raised, convert to `ValueError(f"Duplicate transaction ID: {tx_id}") from exc`.
     e. Debit sender using exact integer subtraction and guard `balance_cents >= ?`:
        ```sql
        UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ? AND balance_cents >= ?
        ```
        Verify `cursor.rowcount == 1`; if not, raise `ValueError(f"Insufficient funds in account {sender_id}")`.
     f. Credit recipient using exact integer addition:
        ```sql
        UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?
        ```
        Verify `cursor.rowcount == 1`; if not, raise `ValueError(f"Recipient account not found: {recipient_id}")`.
     g. Compute returned exact balances:
        - `new_sender_balance = sender_balance - amount_cents`
        - `new_recipient_balance = recipient_balance + amount_cents`
     h. Execute `RELEASE SAVEPOINT ledger_transfer`, and if `started_tx and conn.in_transaction`, call `conn.commit()`.
   - In `except Exception:`:
     - Execute `ROLLBACK TO SAVEPOINT ledger_transfer` and `RELEASE SAVEPOINT ledger_transfer`.
     - If `started_tx and conn.in_transaction`, call `conn.rollback()`.
     - Re-raise the exception unchanged.
3. Return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.

### Conservation Invariant Proof
Before a valid transfer, total balance across sender and recipient is $B_s + B_r$. After commit, total balance is $(B_s - a) + (B_r + a) = B_s + B_r$ using exact Python/SQLite integer arithmetic. On any failure at steps (a)–(h), `ROLLBACK TO SAVEPOINT ledger_transfer` reverts all DML statements (the `transfers` insert and any `accounts` updates), leaving balances and transfer history identical to pre-call state.

---

## 5. Error Handling Matrix

| Condition | Function(s) | Exception Raised | DB Mutation |
| :--- | :--- | :--- | :--- |
| Unexpected extra field in model | `AccountRecord`, `TransferReceipt` | `pydantic.ValidationError` | None |
| `bool` or `float` cent value | `create_account`, `transfer_cents`, models | `ValueError` (or `ValidationError` on models) | None |
| Empty / whitespace `account_id` | `create_account`, `get_account` | `ValueError` | None |
| `initial_cents < 0` | `create_account` | `ValueError` | None |
| Duplicate `account_id` | `create_account` | `ValueError` | Rolled back |
| Unknown `account_id` | `get_account` | `ValueError` | None |
| Empty / whitespace `tx_id`, `sender_id`, `recipient_id` | `transfer_cents` | `ValueError` | None |
| `amount_cents <= 0` | `transfer_cents` | `ValueError` | None |
| `sender_id == recipient_id` | `transfer_cents` | `ValueError` | None |
| Unknown `sender_id` or `recipient_id` | `transfer_cents` | `ValueError` | Rolled back |
| Duplicate `tx_id` | `transfer_cents` | `ValueError` | Rolled back |
| Overdraft (`sender_balance < amount_cents`) | `transfer_cents` | `ValueError` | Rolled back |
| Mid-transaction SQLite error | `transfer_cents` | Original `sqlite3.Error` (or `ValueError` for integrity) | Rolled back |

---

## 6. Verification Strategy (`tests/test_ledger_store.py`)

Unit tests will use an in-memory SQLite connection (`sqlite3.connect(":memory:")`) per test fixture and verify:
1. **Schema Idempotency** (`REQ-004`, `REQ-005`): Calling `init_ledger_schema` twice succeeds and preserves existing rows.
2. **Account Lifecycle** (`REQ-006`–`REQ-011`): Positive and zero initial balances, retrieval, empty/whitespace rejection, negative/bool/float rejection, duplicate rejection without mutating existing balance, missing account retrieval rejection.
3. **Atomic Transfers** (`REQ-012`–`REQ-020`): Valid transfer receipt and updated balances, total-cents conservation across multiple transfers, non-positive/bool/float amount rejection, self-transfer rejection, missing sender/recipient rejection, duplicate `tx_id` rejection, overdraft rejection with subsequent reuse of the unrecorded `tx_id`, and mid-transaction failure rollback (e.g., via a SQLite trigger or constraint failure verifying zero partial mutation).
4. **Security & Contracts** (`REQ-001`–`REQ-003`, `REQ-021`): SQL injection payload stored and retrieved literally without dropping tables; `AccountRecord` and `TransferReceipt` reject extra fields with `pydantic.ValidationError` and reject `bool`/`float` cent fields.
