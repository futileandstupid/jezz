# Design Document: SQLite Ledger Store (`ledger_store`)

## 1. Architectural Overview

`ledger_store` is a cohesive, two-module Python 3.14 package providing an atomic, exact-cent financial ledger backed by SQLite (`sqlite3`) and validated with Pydantic v2 (`pydantic`).

The architecture separates **data contracts** from **transactional persistence**:

- **`src/ledger_store/contracts.py`**: Defines strict, immutable-by-convention Pydantic v2 models (`AccountRecord`, `TransferReceipt`) that enforce exact integer types, domain bounds, and rejection of unexpected extra fields.
- **`src/ledger_store/repository.py`**: Owns SQLite DDL schema initialization, input validation helpers, parameterized SQL execution (`?` placeholders exclusively), and atomic transaction management (`commit` / `rollback`).
- **`src/ledger_store/__init__.py`**: Package initializer re-exporting the public contracts and repository functions.
- **`tests/test_ledger_store.py`**: Comprehensive `pytest` suite covering schema idempotency, account CRUD, atomic transfers, cent conservation, rollback guarantees, Pydantic strictness, and SQL injection resistance.

### Design Invariants
1. **Exact Integer Arithmetic (Article III)**: All monetary values are Python `int` cents. `bool` and `float` are explicitly rejected at both the repository boundary and the Pydantic contract layer. Every committed transfer satisfies `sender_before + recipient_before == sender_after + recipient_after`.
2. **Parameterized SQL Only (Article IV)**: Every SQL query and DML statement uses `?` positional placeholders. User-supplied identifiers are never interpolated into SQL strings.
3. **Atomic All-or-Nothing Mutations (Article V)**: Every mutating operation commits only after all checks and writes succeed, and explicitly rolls back on any validation or database error.
4. **Descriptive Failure Modes (Article V)**: Invalid inputs, unknown accounts, duplicate IDs, and overdrafts raise descriptive `ValueError` exceptions without swallowing underlying errors silently.

---

## 2. Package Layout & Module Architecture

```text
src/
  ledger_store/
    __init__.py        # Public re-exports
    contracts.py       # Pydantic v2 strict data models
    repository.py      # SQLite schema & transactional ledger operations
tests/
  test_ledger_store.py # pytest unit and integration tests
```

### Module Dependency Graph

```text
tests/test_ledger_store.py
  ├──> ledger_store.contracts
  └──> ledger_store.repository ──> ledger_store.contracts
                               └──> sqlite3 (stdlib)
```

`contracts.py` has zero dependency on `sqlite3` or `repository.py`, keeping data modeling cleanly decoupled from storage.

---

## 3. Public Data Contracts (`src/ledger_store/contracts.py`)

Both models inherit from `pydantic.BaseModel` and configure `ConfigDict(extra="forbid", strict=True)` so that:
- Any unexpected extra keyword argument raises `pydantic.ValidationError` (REQ-19).
- `strict=True` prevents implicit coercion of `float`, `bool`, or `str` into `int` fields, enforcing exact integer cent values (REQ-18, REQ-19).

### Exact Class Definitions

```python
from pydantic import BaseModel, ConfigDict, Field, field_validator


def _require_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("Identifier must not be empty or whitespace-only")
    return value


class AccountRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)

    @field_validator("account_id")
    @classmethod
    def _validate_account_id(cls, value: str) -> str:
        return _require_non_blank(value)


class TransferReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)

    @field_validator("tx_id")
    @classmethod
    def _validate_tx_id(cls, value: str) -> str:
        return _require_non_blank(value)
```

### Contract Guarantees
| Model | Field | Type | Constraints |
|---|---|---|---|
| `AccountRecord` | `account_id` | `str` | Non-empty, non-whitespace-only |
| `AccountRecord` | `balance_cents` | `int` | Strict `int` (no `bool`/`float`), `>= 0` |
| `TransferReceipt` | `tx_id` | `str` | Non-empty, non-whitespace-only |
| `TransferReceipt` | `sender_balance_cents` | `int` | Strict `int`, `>= 0` |
| `TransferReceipt` | `recipient_balance_cents` | `int` | Strict `int`, `>= 0` |
| `TransferReceipt` | `amount_cents` | `int` | Strict `int`, `> 0` |

---

## 4. Database Schema Design

`init_ledger_schema(conn)` creates two tables idempotently using `CREATE TABLE IF NOT EXISTS` (REQ-01, REQ-02):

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
    FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
);
```

### Schema Integrity Properties
- `accounts.account_id TEXT PRIMARY KEY`: Guarantees unique account identifiers at the database level (REQ-06).
- `accounts.balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)`: Database-level defense-in-depth against negative balances / overdrafts (REQ-05, REQ-15).
- `transfers.tx_id TEXT PRIMARY KEY`: Guarantees idempotent uniqueness of transaction IDs and prevents duplicate postings (REQ-14).
- `transfers.amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)`: Database-level guard against zero or negative transfer amounts (REQ-11).
- `CREATE TABLE IF NOT EXISTS`: Ensures repeated calls to `init_ledger_schema(conn)` do not drop or alter existing rows (REQ-02).

---

## 5. Public Repository Interface & Algorithms (`src/ledger_store/repository.py`)

### 5.1 Private Validation Helpers

To avoid duplicated validation logic and ensure consistent `ValueError` messages before any SQL execution:

```python
def _validate_identifier(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _validate_exact_cents(value: int, field_name: str, *, min_value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact int, got {type(value).__name__}")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {value}")
    return value
```

> Note: In Python, `isinstance(True, int)` is `True`, so `isinstance(value, bool)` is explicitly checked first to reject booleans.

### 5.2 `init_ledger_schema(conn: sqlite3.Connection) -> None`

**Algorithm:**
1. Execute `CREATE TABLE IF NOT EXISTS accounts (...)` via `conn.execute(...)`.
2. Execute `CREATE TABLE IF NOT EXISTS transfers (...)` via `conn.execute(...)`.
3. Call `conn.commit()`.
4. On any exception, call `conn.rollback()` and re-raise.

**Requirements Covered:** REQ-01, REQ-02.

### 5.3 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`

**Algorithm:**
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-04).
2. Validate `initial_cents` via `_validate_exact_cents(initial_cents, "initial_cents", min_value=0)` (REQ-05).
3. Within a `try` block:
   - Execute parameterized SQL:
     ```sql
     INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
     ```
     with `(account_id, initial_cents)` (REQ-03, REQ-17).
   - Construct `record = AccountRecord(account_id=account_id, balance_cents=initial_cents)`.
   - Call `conn.commit()`.
   - Return `record`.
4. Error handling:
   - `except sqlite3.IntegrityError as exc`: Call `conn.rollback()`, then `raise ValueError(f"Account already exists: {account_id!r}") from exc` (REQ-06).
   - `except Exception`: Call `conn.rollback()` and re-raise.

**Requirements Covered:** REQ-03, REQ-04, REQ-05, REQ-06, REQ-17, REQ-18, REQ-19.

### 5.4 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`

**Algorithm:**
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")` (REQ-08).
2. Execute parameterized query:
   ```sql
   SELECT account_id, balance_cents FROM accounts WHERE account_id = ?
   ```
   with `(account_id,)` (REQ-07, REQ-17).
3. Fetch single row via `cursor.fetchone()`.
4. If `row is None`, raise `ValueError(f"Account not found: {account_id!r}")` (REQ-08).
5. Return `AccountRecord(account_id=row[0], balance_cents=row[1])` (REQ-07, REQ-19).

**Requirements Covered:** REQ-07, REQ-08, REQ-17, REQ-19.

### 5.5 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`

**Algorithm:**
1. **Upfront Input Validation (no DB writes):**
   - Validate `tx_id` via `_validate_identifier(tx_id, "tx_id")` (REQ-10).
   - Validate `sender_id` via `_validate_identifier(sender_id, "sender_id")` (REQ-13).
   - Validate `recipient_id` via `_validate_identifier(recipient_id, "recipient_id")` (REQ-13).
   - Reject self-transfers: if `sender_id == recipient_id`, raise `ValueError("sender_id and recipient_id must be distinct")` (REQ-12).
   - Validate `amount_cents` via `_validate_exact_cents(amount_cents, "amount_cents", min_value=1)` (REQ-11).
2. **Atomic Transactional Execution:**
   Inside a `try` block:
   - **Fetch sender balance:**
     ```sql
     SELECT balance_cents FROM accounts WHERE account_id = ?
     ```
     with `(sender_id,)`. If not found, raise `ValueError(f"Unknown sender account: {sender_id!r}")` (REQ-13).
   - **Fetch recipient balance:**
     ```sql
     SELECT balance_cents FROM accounts WHERE account_id = ?
     ```
     with `(recipient_id,)`. If not found, raise `ValueError(f"Unknown recipient account: {recipient_id!r}")` (REQ-13).
   - **Overdraft check:**
     If `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds for account {sender_id!r}: balance={sender_balance}, requested={amount_cents}")` (REQ-15).
   - **Exact integer balance computation (REQ-18):**
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
   - **Record transfer row (enforces unique `tx_id`):**
     ```sql
     INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents)
     VALUES (?, ?, ?, ?)
     ```
     with `(tx_id, sender_id, recipient_id, amount_cents)`.
     If `sqlite3.IntegrityError` is raised (duplicate `tx_id`), catch it, call `conn.rollback()`, and raise `ValueError(f"Duplicate transaction id: {tx_id!r}") from exc` (REQ-14).
   - **Debit sender (guarded update):**
     ```sql
     UPDATE accounts
     SET balance_cents = balance_cents - ?
     WHERE account_id = ? AND balance_cents >= ?
     ```
     with `(amount_cents, sender_id, amount_cents)`.
     Verify `cursor.rowcount == 1`; if not, raise `ValueError(f"Failed to debit sender account {sender_id!r}")` (triggers rollback).
   - **Credit recipient:**
     ```sql
     UPDATE accounts
     SET balance_cents = balance_cents + ?
     WHERE account_id = ?
     ```
     with `(amount_cents, recipient_id)`.
     Verify `cursor.rowcount == 1`; if not, raise `ValueError(f"Failed to credit recipient account {recipient_id!r}")` (triggers rollback).
   - **Build receipt & commit:**
     Construct `receipt = TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.
     Call `conn.commit()`.
     Return `receipt` (REQ-09).
3. **Rollback Guarantee (REQ-15, REQ-16):**
   - `except sqlite3.IntegrityError as exc`: `conn.rollback()`; raise `ValueError(f"Transfer integrity violation for tx_id {tx_id!r}: {exc}") from exc`.
   - `except Exception`: `conn.rollback()`; re-raise.

> **Atomicity Note:** Because `INSERT INTO transfers`, `UPDATE accounts` (debit), and `UPDATE accounts` (credit) all execute within a single SQLite transaction before `conn.commit()`, any failure at any step invokes `conn.rollback()`, ensuring zero partial debits, zero partial credits, and zero orphan transfer rows.

---

## 6. Error-Handling Matrix

| Condition | Triggering Function(s) | Exception Raised | DB Side Effects |
|---|---|---|---|
| Empty or whitespace-only `account_id` | `create_account`, `get_account`, `transfer_cents` | `ValueError` | None |
| Empty or whitespace-only `tx_id` | `transfer_cents` | `ValueError` | None |
| `initial_cents < 0` or `bool`/`float`/non-`int` | `create_account` | `ValueError` | None |
| Duplicate `account_id` | `create_account` | `ValueError` | Rolled back; existing balance untouched |
| Unknown `account_id` | `get_account`, `transfer_cents` | `ValueError` | None / Rolled back |
| `amount_cents <= 0` or `bool`/`float`/non-`int` | `transfer_cents` | `ValueError` | None |
| `sender_id == recipient_id` | `transfer_cents` | `ValueError` | None |
| Duplicate `tx_id` | `transfer_cents` | `ValueError` | Rolled back; balances unchanged |
| `amount_cents > sender.balance_cents` | `transfer_cents` | `ValueError` | Rolled back; balances & `transfers` unchanged |
| Mid-transfer SQLite error (e.g., constraint/trigger failure) | `transfer_cents` | `ValueError` / `sqlite3.Error` | Rolled back atomically |
| Unexpected extra fields or wrong types on models | `AccountRecord`, `TransferReceipt` | `pydantic.ValidationError` | N/A |

---

## 7. Security & Containment Analysis

- **SQL Injection Prevention (REQ-17)**: All dynamic values (`account_id`, `balance_cents`, `tx_id`, `sender_id`, `recipient_id`, `amount_cents`) are bound via SQLite `?` parameters. Payloads such as `"evil'; DROP TABLE accounts; --"` are stored and queried as literal strings without altering SQL structure.
- **Type Confusion & Precision Loss Prevention (REQ-18, REQ-19)**: Rejecting `float` and `bool` prevents IEEE-754 rounding drift and accidental `True == 1` / `False == 0` coercion.
- **Extra Field Containment (REQ-19)**: `ConfigDict(extra="forbid", strict=True)` rejects untrusted or unexpected attributes on `AccountRecord` and `TransferReceipt`.

---

## 8. Verification & Test Strategy (`tests/test_ledger_store.py`)

The `pytest` suite will use a fresh in-memory `sqlite3.connect(":memory:")` fixture per test to guarantee isolation and fast execution:

1. **Schema Idempotency (REQ-01, REQ-02)**:
   - Calling `init_ledger_schema(conn)` twice succeeds and preserves existing rows.
2. **Account Lifecycle (REQ-03..REQ-08)**:
   - Create accounts with positive and `0` balances; retrieve via `get_account`.
   - Reject empty/whitespace `account_id`, negative `initial_cents`, `float` and `bool` values, and duplicate `account_id`.
   - Reject `get_account` on missing or empty `account_id`.
3. **Atomic Transfers & Cent Conservation (REQ-09..REQ-16, REQ-18)**:
   - Valid transfer updates both balances and returns exact `TransferReceipt`; sum of balances is conserved.
   - Transferring entire balance reduces sender to `0`.
   - Reject empty/whitespace `tx_id`, `amount_cents <= 0`, `float`/`bool` amounts, self-transfers, unknown sender/recipient, duplicate `tx_id`, and overdrafts; assert balances and `transfers` table remain untouched after every failure.
   - Simulate mid-transfer SQLite failure (e.g., via a temporary SQLite `BEFORE UPDATE` trigger raising `ABORT` on recipient credit) to verify full rollback of both sender debit and `transfers` insert (REQ-16).
4. **Security & Model Strictness (REQ-17, REQ-19)**:
   - SQL injection payload in `account_id` is stored/retrieved literally while existing accounts remain intact.
   - `AccountRecord` and `TransferReceipt` reject extra fields, `float` cents, and `bool` cents with `pydantic.ValidationError`.
