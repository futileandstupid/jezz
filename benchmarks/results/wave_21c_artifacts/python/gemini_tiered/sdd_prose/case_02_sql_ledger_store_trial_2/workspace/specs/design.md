# Design Document: `ledger_store` SQLite Ledger Package

## 1. Architecture & Module Layout

The `ledger_store` package is organized into two cohesive production modules plus a package entry point and a `pytest` verification suite, targeting Python 3.14:

```text
src/
  ledger_store/
    __init__.py        # Public package re-exports (__all__)
    contracts.py       # Strict Pydantic v2 data models (AccountRecord, TransferReceipt)
    repository.py      # SQLite schema DDL, transactional helpers, and ledger operations
tests/
  test_ledger_store.py # pytest unit tests covering normal flows, atomicity, and edge cases
```

### Architectural Principles
- **Strict Separation of Concerns**: `contracts.py` defines immutable-shape Pydantic v2 schemas with zero database dependencies; `repository.py` owns SQLite persistence, input validation, and transactional atomicity.
- **Zero Floating-Point Arithmetic**: Every monetary value (`balance_cents`, `initial_cents`, `amount_cents`, `sender_balance_cents`, `recipient_balance_cents`) is represented and manipulated strictly as Python `int` (rejecting `float` and `bool`) and stored in SQLite as `INTEGER`.
- **Defense in Depth**: All invariants (non-empty IDs, non-negative balances, positive transfer amounts, no self-transfers, unique `tx_id`, foreign key existence) are enforced both in Python pre-validation and via SQLite `PRIMARY KEY`, `FOREIGN KEY`, and `CHECK` constraints.
- **Parameterized SQL Exclusively**: Every dynamic value is bound through `?` placeholders; no string formatting or interpolation is used to construct SQL statements.

---

## 2. Public Types & Function Signatures

### `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

**Contract Guarantees (REQ-003)**:
- `extra="forbid"` rejects any unexpected fields during instantiation or `model_validate(...)` with `pydantic.ValidationError`.
- `strict=True` prevents implicit coercion from `float`, `bool`, or numeric `str` into `int` (and non-`str` into `str`), ensuring exact integer cent semantics.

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

Re-exports the public symbols (`AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, `transfer_cents`) via `__all__`.

---

## 3. SQLite Schema Design

`init_ledger_schema(conn)` enables foreign key enforcement (when not already inside an active transaction) and executes static, idempotent DDL:

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY CHECK (length(trim(account_id)) > 0),
    balance_cents INTEGER NOT NULL CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY CHECK (length(trim(tx_id)) > 0),
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    CHECK (sender_id != recipient_id)
);
```

### Constraint Rationale
- `CREATE TABLE IF NOT EXISTS` ensures repeated calls to `init_ledger_schema(conn)` are idempotent (REQ-001).
- `typeof(...) = 'integer'` prevents SQLite dynamic typing from silently accepting `REAL` values even if rows are touched directly.
- `balance_cents >= 0` and `amount_cents > 0` enforce non-negative account balances and strictly positive transfers at the storage layer.
- `tx_id TEXT PRIMARY KEY` enforces transfer idempotency uniqueness.
- `REFERENCES accounts(account_id)` and `CHECK (sender_id != recipient_id)` enforce referential integrity and forbid self-transfers.

---

## 4. Transaction & Atomicity Strategy

To guarantee atomicity across all `sqlite3.Connection.isolation_level` configurations (default `""`, `"DEFERRED"`, `"IMMEDIATE"`, or `None` autocommit) and support nested caller transactions safely, `repository.py` uses a private context manager built on SQLite `SAVEPOINT`:

```python
from collections.abc import Iterator
from contextlib import contextmanager

@contextmanager
def _atomic_savepoint(conn: sqlite3.Connection, name: str = "ledger_op") -> Iterator[None]:
    conn.execute(f"SAVEPOINT {name}")
    try:
        yield
    except BaseException:
        conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
        conn.execute(f"RELEASE SAVEPOINT {name}")
        raise
    else:
        conn.execute(f"RELEASE SAVEPOINT {name}")
```

- `name` is strictly an internal constant identifier (never user-supplied).
- If the connection is not currently in a transaction, SQLite starts a transaction on `SAVEPOINT` and commits it on `RELEASE SAVEPOINT`.
- If any exception occurs mid-operation (validation error, `sqlite3.IntegrityError`, or unexpected database failure), `ROLLBACK TO SAVEPOINT` undoes every statement executed within the block before `RELEASE SAVEPOINT` cleans up the savepoint and re-raises the original exception (REQ-017).

---

## 5. Internal Validation Helpers & Function Algorithms

### Internal Helpers (`repository.py`)

1. **`_validate_non_empty_id(value: str, field_name: str) -> str`**
   - Verifies `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` otherwise.
   - Returns `value` unmodified so literal identifiers (including punctuation or SQL metacharacters) are preserved faithfully.

2. **`_validate_exact_int(value: int, field_name: str, *, min_value: int) -> int`**
   - Verifies `isinstance(value, int) and not isinstance(value, bool)` (blocking `bool`, `float`, `str`, `None`).
   - Verifies `value >= min_value`.
   - Raises a descriptive `ValueError` otherwise.

### Public Function Algorithms

#### `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. If `not conn.in_transaction`, execute `PRAGMA foreign_keys = ON`.
2. Inside `_atomic_savepoint(conn, "ledger_init_schema")`:
   - Execute static `CREATE TABLE IF NOT EXISTS accounts (...)`.
   - Execute static `CREATE TABLE IF NOT EXISTS transfers (...)`.
3. Return `None`.

#### `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id` with `_validate_non_empty_id(account_id, "account_id")` (REQ-005).
2. Validate `initial_cents` with `_validate_exact_int(initial_cents, "initial_cents", min_value=0)` (REQ-006).
3. Inside `_atomic_savepoint(conn, "ledger_create_account")`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)` (REQ-002, REQ-004).
   - Catch `sqlite3.IntegrityError as exc` and raise `ValueError(f"Account already exists: {account_id!r}") from exc` (REQ-007).
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

#### `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id` with `_validate_non_empty_id(account_id, "account_id")` (REQ-009).
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)` (REQ-002).
3. Fetch one row. If `row is None`, raise `ValueError(f"Account not found: {account_id!r}")` (REQ-009).
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])` (REQ-008).

#### `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. Validate `tx_id`, `sender_id`, and `recipient_id` via `_validate_non_empty_id` (REQ-013).
2. If `sender_id == recipient_id`, raise `ValueError("Self-transfer is not allowed")` (REQ-012).
3. Validate `amount_cents` via `_validate_exact_int(amount_cents, "amount_cents", min_value=1)` (REQ-011).
4. Inside `_atomic_savepoint(conn, "ledger_transfer_cents")`:
   - Query `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`. If a row exists, raise `ValueError(f"Duplicate transfer tx_id: {tx_id!r}")` (REQ-015).
   - Query `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(sender_id,)`. If `None`, raise `ValueError(f"Sender account not found: {sender_id!r}")` (REQ-014).
   - Query `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(recipient_id,)`. If `None`, raise `ValueError(f"Recipient account not found: {recipient_id!r}")` (REQ-014).
   - Extract `sender_balance: int` and `recipient_balance: int`.
   - If `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds for account {sender_id!r}: balance={sender_balance}, requested={amount_cents}")` (REQ-016).
   - Compute exact integer balances:
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
     - Conservation invariant holds strictly: `new_sender_balance + new_recipient_balance == sender_balance + recipient_balance`.
   - Insert transfer record:
     `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     Catch `sqlite3.IntegrityError as exc` and raise `ValueError(f"Transfer rejected by integrity constraint for tx_id={tx_id!r}") from exc`.
   - Debit sender:
     `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_sender_balance, sender_id)`.
   - Credit recipient:
     `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_recipient_balance, recipient_id)`.
5. Return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)` (REQ-010).

---

## 6. Error-Handling & Requirements Traceability Matrix

| Condition | Triggering Function | Exception Raised | DB Mutation | Requirement |
|---|---|---|---|---|
| Repeated schema init | `init_ledger_schema` | None (idempotent) | Tables ensured | REQ-001 |
| SQL metacharacters in IDs | All repository functions | None (stored literally) | Parameterized `?` | REQ-002 |
| Extra/wrong-type fields | `AccountRecord`, `TransferReceipt` | `pydantic.ValidationError` | N/A | REQ-003 |
| Empty/whitespace `account_id` | `create_account`, `get_account` | `ValueError` | None | REQ-005, REQ-009 |
| `initial_cents < 0`, `float`, `bool` | `create_account` | `ValueError` | None | REQ-006 |
| Duplicate `account_id` | `create_account` | `ValueError` | Rolled back | REQ-007 |
| Unknown `account_id` | `get_account` | `ValueError` | None | REQ-009 |
| `amount_cents <= 0`, `float`, `bool` | `transfer_cents` | `ValueError` | None | REQ-011 |
| `sender_id == recipient_id` | `transfer_cents` | `ValueError` | None | REQ-012 |
| Empty/whitespace `tx_id`/IDs | `transfer_cents` | `ValueError` | None | REQ-013 |
| Unknown sender or recipient | `transfer_cents` | `ValueError` | Rolled back | REQ-014 |
| Duplicate `tx_id` | `transfer_cents` | `ValueError` | Rolled back | REQ-015 |
| `sender.balance_cents < amount_cents` | `transfer_cents` | `ValueError` | Rolled back | REQ-016 |
| Mid-transfer SQL/runtime error | `transfer_cents` | Re-raised (`ValueError` / DB error) | Full savepoint rollback | REQ-017 |

---

## 7. Verification Strategy (`tests/test_ledger_store.py`)

The `pytest` suite will use a fresh in-memory `sqlite3.Connection` fixture (`sqlite3.connect(":memory:")`) initialized via `init_ledger_schema(conn)` and verify:
1. **Schema Idempotency**: Calling `init_ledger_schema(conn)` twice succeeds and creates `accounts` and `transfers`.
2. **Account Lifecycle**: Creating accounts with positive and zero balances, retrieving via `get_account`, rejecting empty/whitespace IDs, negative/float/boolean `initial_cents`, duplicate accounts, and unknown account lookups.
3. **Atomic Transfers & Conservation**: Valid transfers, full-balance drain to `0`, multi-hop transfers conserving total ledger cents, rejection of `<= 0` / float / bool amounts, self-transfers, empty IDs, unknown sender/recipient, duplicate `tx_id`, and overdrafts — asserting balances and `transfers` row count remain unchanged after every rejected call.
4. **Mid-Transfer Rollback Atomicity**: Using a SQLite trigger (e.g., `BEFORE UPDATE ON accounts` raising `ABORT` on recipient credit) to force a mid-transfer failure and verifying that the sender debit and `transfers` insert are completely rolled back.
5. **Security & Contracts**: SQL injection payloads stored literally without table corruption; `AccountRecord` and `TransferReceipt` rejecting extra fields, floats, and booleans via `ValidationError`.
