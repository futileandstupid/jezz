# design.md
# Architecture & Design: `ledger_store` SQLite Ledger Package

## 1. Overview & Architectural Principles

`ledger_store` is a Python 3.14 package implementing an atomic, integer-exact financial ledger persisted in SQLite. The design follows strict separation of concerns:

- **`src/ledger_store/contracts.py`**: Defines immutable-by-convention, strictly validated Pydantic v2 data models (`AccountRecord`, `TransferReceipt`) with `extra="forbid"`.
- **`src/ledger_store/repository.py`**: Owns SQLite DDL initialization, input validation, transactional boundaries, parameterized SQL execution (`?`), and domain exception translation (`ValueError`).
- **`tests/test_ledger_store.py`**: `pytest` unit test suite verifying normal flows, boundary/error cases, cent conservation, and rollback atomicity.

### Core Invariants
1. **Exact Integer Arithmetic**: All monetary values use Python `int` and SQLite `INTEGER`. Floating-point values (`float`) and booleans (`bool`, which subclasses `int` in Python) are explicitly rejected.
2. **Parameterized SQL Only**: Every SQL statement uses `?` placeholders; string interpolation of user inputs into SQL is prohibited.
3. **Strict Atomicity**: All mutating operations execute within an explicit transaction (`BEGIN IMMEDIATE` or `SAVEPOINT` when nested), ensuring zero partial mutations on any validation or SQL error.
4. **Descriptive Domain Errors**: Invalid inputs, missing accounts, duplicate IDs, and overdrafts raise descriptive `ValueError` exceptions without swallowing errors.

---

## 2. Module & Package Layout

```
src/
  ledger_store/
    __init__.py        # Optional package marker / public re-exports
    contracts.py       # Pydantic v2 models: AccountRecord, TransferReceipt
    repository.py      # SQLite schema & CRUD/transfer operations
tests/
  test_ledger_store.py # pytest suite covering REQ-1..REQ-17 and all scenarios
```

---

## 3. Exact Public Type & Function Definitions

### 3.1 `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Persisted ledger account snapshot with exact integer cent balance."""

    model_config = ConfigDict(extra="forbid")
    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Result of a committed atomic transfer between two ledger accounts."""

    model_config = ConfigDict(extra="forbid")
    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

### 3.2 `src/ledger_store/repository.py`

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

---

## 4. Database Schema Design

`init_ledger_schema(conn)` enables foreign-key enforcement (`PRAGMA foreign_keys = ON`) and idempotently creates two normalized tables using `CREATE TABLE IF NOT EXISTS`:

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
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (sender_id) REFERENCES accounts (account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts (account_id),
    CHECK (sender_id <> recipient_id)
);
```

### Schema Guarantees
- **Primary Keys**: `accounts.account_id` and `transfers.tx_id` enforce uniqueness at the storage layer, backing `REQ-1`, `REQ-7`, and `REQ-15`.
- **Storage-Layer Constraints**: `CHECK (balance_cents >= 0)`, `CHECK (amount_cents > 0)`, `CHECK (sender_id <> recipient_id)`, and `FOREIGN KEY` constraints provide defense-in-depth alongside Python-level validation.

---

## 5. Algorithms & Internal Helpers

### 5.1 Input Validation Helpers

To avoid duplicated validation logic across `create_account`, `get_account`, and `transfer_cents`, `repository.py` defines two focused internal helpers:

1. `_validate_non_empty_id(value: str, field_name: str) -> str`
   - Checks `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` on failure.
   - Returns `value` verbatim (preserving exact caller identifier without silent normalization).

2. `_validate_cent_amount(value: int, field_name: str, *, allow_zero: bool) -> int`
   - Rejects booleans and non-integers: `if isinstance(value, bool) or not isinstance(value, int): raise ValueError(...)`.
   - Enforces `value >= 0` when `allow_zero=True` (`create_account`), or `value > 0` when `allow_zero=False` (`transfer_cents`).
   - Raises a descriptive `ValueError` on violation.

### 5.2 Transaction Management (`_ledger_transaction`)

Python's `sqlite3.Connection` behavior depends on `isolation_level` (e.g., `""`, `"DEFERRED"`, or `None` for autocommit). To guarantee strict atomicity regardless of how the caller opened `conn`, a private context manager `_ledger_transaction(conn: sqlite3.Connection)` manages the transaction boundary:

- **When `conn.in_transaction` is `False`**:
  - Executes `BEGIN IMMEDIATE` (acquiring a write lock up front to prevent mid-transfer write-lock upgrades/deadlocks).
  - On normal exit: executes `COMMIT`.
  - On any exception: executes `ROLLBACK` and re-raises.
- **When `conn.in_transaction` is `True`** (caller already started a transaction):
  - Executes `SAVEPOINT ledger_op`.
  - On normal exit: executes `RELEASE SAVEPOINT ledger_op`.
  - On any exception: executes `ROLLBACK TO SAVEPOINT ledger_op` followed by `RELEASE SAVEPOINT ledger_op`, and re-raises.

### 5.3 Operation Flows

#### `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Execute `conn.execute("PRAGMA foreign_keys = ON")`.
2. Inside `_ledger_transaction(conn)`, execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)`.

#### `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")`.
2. Validate `initial_cents` via `_validate_cent_amount(initial_cents, "initial_cents", allow_zero=True)`.
3. Inside `_ledger_transaction(conn)`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)`.
   - Catch `sqlite3.IntegrityError` and raise `ValueError(f"Account {account_id!r} already exists") from exc` (context manager rolls back).
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

#### `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")`.
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)`.
3. Fetch one row. If `row is None`, raise `ValueError(f"Account {account_id!r} does not exist")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

#### `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. **Fail-fast input validation (before opening write transaction)**:
   - `_validate_non_empty_id(tx_id, "tx_id")`
   - `_validate_non_empty_id(sender_id, "sender_id")`
   - `_validate_non_empty_id(recipient_id, "recipient_id")`
   - If `sender_id == recipient_id`: raise `ValueError("sender_id and recipient_id must be distinct")`.
   - `_validate_cent_amount(amount_cents, "amount_cents", allow_zero=False)`
2. **Atomic execution inside `_ledger_transaction(conn)`**:
   - **Idempotency / Duplicate `tx_id` check**:
     - Execute `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`.
     - If a row exists, raise `ValueError(f"Duplicate transaction id {tx_id!r}")`.
   - **Account existence & balance lookup**:
     - Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id IN (?, ?)` with `(sender_id, recipient_id)`.
     - Build `balances: dict[str, int] = {row[0]: row[1] for row in rows}`.
     - If `sender_id not in balances`: raise `ValueError(f"Sender account {sender_id!r} does not exist")`.
     - If `recipient_id not in balances`: raise `ValueError(f"Recipient account {recipient_id!r} does not exist")`.
   - **Overdraft check**:
     - `sender_balance = balances[sender_id]`
     - `recipient_balance = balances[recipient_id]`
     - If `sender_balance < amount_cents`: raise `ValueError(f"Insufficient funds in {sender_id!r}: balance={sender_balance}, requested={amount_cents}")`.
   - **Exact integer balance computation & persistence**:
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
     - Execute `UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ? AND balance_cents >= ?` with `(amount_cents, sender_id, amount_cents)`.
     - Verify `cursor.rowcount == 1`; otherwise raise `ValueError("Failed to debit sender account")`.
     - Execute `UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?` with `(amount_cents, recipient_id)`.
     - Verify `cursor.rowcount == 1`; otherwise raise `ValueError("Failed to credit recipient account")`.
     - Execute `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     - If `sqlite3.IntegrityError` is raised on any write, translate to `ValueError` (`from exc`), triggering full rollback in `_ledger_transaction`.
3. Return:
   ```python
   TransferReceipt(
       tx_id=tx_id,
       sender_balance_cents=new_sender_balance,
       recipient_balance_cents=new_recipient_balance,
       amount_cents=amount_cents,
   )
   ```

---

## 6. Error-Handling & Requirement Traceability Matrix

| Condition | Requirement(s) | Exception / Behavior | DB Mutation |
|---|---|---|---|
| Schema initialized twice | REQ-1 | Succeeds idempotently | Tables preserved |
| Extra/invalid Pydantic fields | REQ-2 | `pydantic.ValidationError` (`extra="forbid"`) | N/A |
| `float` or `bool` passed as cents | REQ-3 | `ValueError` | None |
| Empty/whitespace `account_id` | REQ-5, REQ-9 | `ValueError` | None |
| `initial_cents < 0` | REQ-6 | `ValueError` | None |
| Duplicate `account_id` | REQ-7 | `ValueError` (from `IntegrityError`) | None |
| Unknown `account_id` in `get_account` | REQ-9 | `ValueError` | None |
| Empty/whitespace `tx_id` | REQ-11 | `ValueError` | None |
| `amount_cents <= 0` | REQ-12 | `ValueError` | None |
| `sender_id == recipient_id` | REQ-13 | `ValueError` | None |
| Missing sender or recipient | REQ-14 | `ValueError` | None |
| Duplicate `tx_id` | REQ-15 | `ValueError` | None |
| `sender.balance_cents < amount_cents` | REQ-16 | `ValueError` | None |
| Mid-transfer SQL/constraint error | REQ-17 | Rollback via `_ledger_transaction`, re-raise | Zero partial mutations |

---

## 7. Verification Strategy (`tests/test_ledger_store.py`)

`tests/test_ledger_store.py` uses an in-memory or `tmp_path` SQLite database per test fixture:
1. **Schema idempotency**: Call `init_ledger_schema(conn)` twice and verify `accounts` and `transfers` exist.
2. **Contract validation**: Verify `AccountRecord` and `TransferReceipt` reject extra fields (`ValidationError`).
3. **Account lifecycle**: Create with `0` and positive cents, retrieve with `get_account`, reject empty/whitespace `account_id`, negative `initial_cents`, `bool`/`float` inputs, and duplicate `account_id` (confirming original balance is intact).
4. **Unknown account lookup**: Verify `get_account` raises `ValueError` for missing or empty IDs.
5. **Atomic transfers & cent conservation**: Execute single and multi-hop transfers, assert `TransferReceipt` fields and invariant `sum(all balances) == initial_total`.
6. **Transfer rejection cases**: Non-positive amounts (`0`, `-50`), self-transfer, unknown sender/recipient, duplicate `tx_id`, overdraft (`balance + 1`), and `bool`/`float` amounts — asserting `ValueError` and unchanged balances/transfer log.
7. **Mid-transfer rollback**: Inject a SQLite trigger or constraint failure on `transfers` `INSERT` (after `UPDATE accounts`) to verify that `sender` and `recipient` balances are completely rolled back to their pre-transfer values (`REQ-17`).
