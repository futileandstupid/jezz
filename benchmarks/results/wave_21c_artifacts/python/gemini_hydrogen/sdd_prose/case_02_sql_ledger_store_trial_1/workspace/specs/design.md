# design.md
# Technical Design: SQLite Ledger Store (`ledger_store`)

## 1. Architecture Overview

The `ledger_store` package implements a deterministic, integer-only monetary ledger backed by Python's standard-library `sqlite3` module and `pydantic` v2 models. All monetary quantities represent exact integer cents (`int`); floating-point types (`float`) are never used anywhere in the codebase.

The package separates data contracts from persistence and transactional logic:

- `src/ledger_store/contracts.py`: Defines immutable/validated Pydantic v2 data transfer objects (`AccountRecord`, `TransferReceipt`).
- `src/ledger_store/repository.py`: Implements SQLite schema provisioning, parameterized CRUD/transfer operations, input validation helpers, and atomic transaction control.
- `tests/test_ledger_store.py`: Comprehensive `pytest` suite verifying every EARS requirement (`REQ-01` through `REQ-15`) and acceptance scenario.

```text
ledger_store/
├── src/
│   └── ledger_store/
│       ├── __init__.py
│       ├── contracts.py
│       └── repository.py
└── tests/
    └── test_ledger_store.py
```

---

## 2. Public Types & Function Signatures

### 2.1 `src/ledger_store/contracts.py`

All models inherit from `pydantic.BaseModel` with strict `ConfigDict(extra="forbid")` (or default strict field validation) to reject unexpected fields in accordance with Article IV.

```python
from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Typed representation of a ledger account and its exact cent balance."""

    model_config = ConfigDict(extra="forbid")

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Typed confirmation of an atomically committed cent transfer."""

    model_config = ConfigDict(extra="forbid")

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

## 3. SQLite Schema Design

`init_ledger_schema(conn)` executes DDL statements idempotently using `CREATE TABLE IF NOT EXISTS`.

### 3.1 `accounts` Table

```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);
```

- `account_id`: Primary key enforcing uniqueness (`REQ-02`, `REQ-06`).
- `balance_cents`: Exact SQLite `INTEGER` with a database-level `CHECK (balance_cents >= 0)` invariant preventing negative balances.

### 3.2 `ledger_transactions` Table

```sql
CREATE TABLE IF NOT EXISTS ledger_transactions (
    tx_id TEXT PRIMARY KEY,
    sender_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    FOREIGN KEY (sender_id) REFERENCES accounts(account_id),
    FOREIGN KEY (recipient_id) REFERENCES accounts(account_id)
);
```

- `tx_id`: Primary key enforcing idempotency and rejecting duplicate transaction IDs (`REQ-02`, `REQ-13`).
- `amount_cents`: Exact SQLite `INTEGER` with `CHECK (amount_cents > 0)`.
- `FOREIGN KEY` constraints ensure referential integrity when `PRAGMA foreign_keys = ON` is enabled.

---

## 4. Internal Helpers & Validation Rules

To avoid duplicating validation logic across `create_account`, `get_account`, and `transfer_cents`, `repository.py` defines small, focused private helpers:

1. `_validate_non_empty_id(value: str, field_name: str) -> str`
   - Verifies `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` otherwise.
   - Returns `value` unchanged (preserving exact ID string if valid).

2. `_validate_exact_int(value: int, field_name: str, *, min_value: int) -> int`
   - Rejects `bool` (since `isinstance(True, int)` is `True` in Python) and non-`int` types (such as `float`) with `ValueError(f"{field_name} must be an exact integer")`.
   - Verifies `value >= min_value`; raises `ValueError(f"{field_name} must be >= {min_value}")` otherwise.
   - Returns `value`.

3. `_fetch_balance(cursor: sqlite3.Cursor, account_id: str) -> int`
   - Executes `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)`.
   - If no row is returned, raises `ValueError(f"Account not found: {account_id!r}")`.
   - Returns `int(row[0])`.

---

## 5. Algorithms & Transaction Semantics

All SQL statements use parameterized `?` placeholders (`REQ-15`).

### 5.1 `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS ledger_transactions (...)` inside `with conn:` so DDL changes are committed cleanly.
2. Safe to invoke multiple times on the same connection (`REQ-01`).

### 5.2 `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")` (`REQ-04`).
2. Validate `initial_cents` via `_validate_exact_int(initial_cents, "initial_cents", min_value=0)` (`REQ-05`).
3. Inside `with conn:`, execute:
   ```sql
   INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
   ```
   with `(account_id, initial_cents)` (`REQ-03`).
4. Catch `sqlite3.IntegrityError` (primary key violation for duplicate `account_id`) and raise `ValueError(f"Account already exists: {account_id!r}") from exc` (`REQ-06`).
5. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 5.3 `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id` via `_validate_non_empty_id(account_id, "account_id")` (`REQ-08`).
2. Query balance via `_fetch_balance(conn.cursor(), account_id)` (`REQ-07`, `REQ-08`).
3. Return `AccountRecord(account_id=account_id, balance_cents=balance_cents)`.

### 5.4 `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. Validate inputs before opening a write transaction:
   - `_validate_non_empty_id(tx_id, "tx_id")` (`REQ-12`)
   - `_validate_non_empty_id(sender_id, "sender_id")` (`REQ-12`)
   - `_validate_non_empty_id(recipient_id, "recipient_id")` (`REQ-12`)
   - If `sender_id == recipient_id`: raise `ValueError("sender_id and recipient_id must be distinct")` (`REQ-11`).
   - `_validate_exact_int(amount_cents, "amount_cents", min_value=1)` (`REQ-10`).
2. Execute the transfer atomically inside `with conn:`:
   - Fetch `sender_balance = _fetch_balance(cursor, sender_id)` (raises `ValueError` if missing, `REQ-12`).
   - Fetch `recipient_balance = _fetch_balance(cursor, recipient_id)` (raises `ValueError` if missing, `REQ-12`).
   - Check overdraft: if `sender_balance < amount_cents`, raise `ValueError(...)` (`REQ-14`). Because no writes have occurred yet and `with conn:` rolls back on exception, both accounts remain untouched.
   - Insert transaction record first:
     ```sql
     INSERT INTO ledger_transactions (tx_id, sender_id, recipient_id, amount_cents)
     VALUES (?, ?, ?, ?)
     ```
     If `sqlite3.IntegrityError` occurs (duplicate `tx_id`), `with conn:` rolls back and we raise `ValueError(f"Duplicate transaction ID: {tx_id!r}") from exc` (`REQ-13`).
   - Compute exact integer balances:
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
   - Update both accounts using parameterized `UPDATE` statements:
     ```sql
     UPDATE accounts SET balance_cents = ? WHERE account_id = ?
     ```
     with `(new_sender_balance, sender_id)` and `(new_recipient_balance, recipient_id)` (`REQ-09`).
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

## 6. Error Handling Matrix

| Condition | Requirement | Exception Raised | DB Mutation |
| :--- | :--- | :--- | :--- |
| Empty / whitespace `account_id` | REQ-04, REQ-08 | `ValueError` | None |
| `initial_cents < 0` or `bool`/`float` | REQ-05, REQ-15 | `ValueError` | None |
| Duplicate `account_id` on create | REQ-06 | `ValueError` | None |
| Unknown `account_id` on get/transfer | REQ-08, REQ-12 | `ValueError` | None |
| Empty / whitespace `tx_id` | REQ-12 | `ValueError` | None |
| `amount_cents <= 0` or `bool`/`float` | REQ-10, REQ-15 | `ValueError` | None |
| `sender_id == recipient_id` | REQ-11 | `ValueError` | None |
| `sender_balance < amount_cents` | REQ-14 | `ValueError` | None (rolled back) |
| Duplicate `tx_id` on transfer | REQ-13 | `ValueError` | None (rolled back) |

---

## 7. Verification Strategy

`tests/test_ledger_store.py` will use an in-memory SQLite fixture (`sqlite3.connect(":memory:")`) initialized via `init_ledger_schema(conn)` and cover:

1. Idempotent `init_ledger_schema` execution (`REQ-01`, `REQ-02`).
2. Account creation and retrieval (`REQ-03`, `REQ-07`), including zero initial balance (`initial_cents=0`).
3. Rejection of empty/whitespace IDs, negative `initial_cents`, `bool`/`float` amounts, and duplicate `account_id` (`REQ-04`, `REQ-05`, `REQ-06`, `REQ-08`, `REQ-15`).
4. Valid atomic `transfer_cents` verifying exact integer conservation (`sender + recipient` invariant) and `TransferReceipt` fields (`REQ-09`).
5. Rejection of `amount_cents <= 0`, self-transfers, empty `tx_id`, unknown sender/recipient, overdrafts, and duplicate `tx_id` with explicit post-failure balance assertions confirming zero partial mutations (`REQ-10` through `REQ-14`).
