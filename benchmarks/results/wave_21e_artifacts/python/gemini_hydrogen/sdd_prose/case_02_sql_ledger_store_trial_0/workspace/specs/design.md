# Design Document: SQLite Ledger Package (`ledger_store`)

## 1. Overview & Architecture

The `ledger_store` package implements a deterministic, atomic SQLite-backed ledger operating strictly in exact integer cents on Python 3.14. Architecture is partitioned into two cohesive modules:

- **`src/ledger_store/contracts.py`**: Defines immutable-friendly Pydantic v2 data transfer models (`AccountRecord`, `TransferReceipt`) with strict field validation.
- **`src/ledger_store/repository.py`**: Manages SQLite DDL initialization, parameterized SQL queries (`?`), input validation, and atomic transaction boundaries.
- **`tests/test_ledger_store.py`**: `pytest` suite verifying schema idempotency, account lifecycle, cent conservation, and rollback guarantees.

### Architectural Principles
- **Exact Integer Arithmetic**: All monetary amounts and balances are `int` cents. `bool` values (a subclass of `int` in Python) and `float` values are explicitly rejected.
- **Parameterized SQL**: Every query and DML statement uses `?` placeholders; no string formatting or interpolation is used for SQL values.
- **Transactional Atomicity**: Transfers execute within an explicit transaction/savepoint boundary so any validation failure, constraint violation, or runtime error rolls back all partial mutations.
- **Fail-Fast Validation**: Invalid inputs and database integrity violations raise descriptive `ValueError` exceptions without silent exception swallowing.

---

## 2. Module & File Layout

```text
src/
  ledger_store/
    __init__.py
    contracts.py
    repository.py
tests/
  test_ledger_store.py
```

---

## 3. Data Models (`src/ledger_store/contracts.py`)

### Exact Public Definitions

```python
from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Snapshot of a ledger account balance in exact integer cents."""

    model_config = ConfigDict(extra="forbid")

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Receipt returned after an atomic cent transfer between two accounts."""

    model_config = ConfigDict(extra="forbid")

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

### Model Invariants
- `extra="forbid"` ensures unexpected fields are rejected during model instantiation or deserialization.
- `balance_cents`, `sender_balance_cents`, `recipient_balance_cents`, and `amount_cents` represent exact integer cents.

---

## 4. Repository & Algorithms (`src/ledger_store/repository.py`)

### 4.1 Database Schema

`init_ledger_schema(conn)` provisions two tables idempotently:

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY,
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0)
);
```

### 4.2 Internal Validation & Query Helpers

To avoid duplicated validation and query logic across public functions:

1. **`_validate_identifier(value: str, field_name: str) -> str`**
   - Verifies `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` otherwise.
   - Returns `value` unchanged (preserving exact identifier characters).

2. **`_validate_exact_int(value: int, field_name: str, *, min_value: int) -> int`**
   - Rejects `bool` (`isinstance(value, bool)`) and non-`int` (`not isinstance(value, int)`), raising `ValueError(f"{field_name} must be an exact integer")`.
   - Rejects `value < min_value`, raising `ValueError(f"{field_name} must be >= {min_value}")`.
   - Returns `value`.

3. **`_fetch_account_balance(conn: sqlite3.Connection, account_id: str) -> int`**
   - Executes `SELECT balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)`.
   - If no row is returned, raises `ValueError(f"Account '{account_id}' does not exist")`.
   - Returns `int(row[0])`.

### 4.3 Public Function Specifications & Algorithms

#### `init_ledger_schema(conn: sqlite3.Connection) -> None`
- Executes `PRAGMA foreign_keys = ON;` and the `CREATE TABLE IF NOT EXISTS` statements for `accounts` and `transfers`.
- Commits the DDL changes via `conn.commit()` if `conn.in_transaction` is true.
- Idempotent: repeated calls succeed without error or data loss.

#### `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id = _validate_identifier(account_id, "account_id")`.
2. Validate `initial_cents = _validate_exact_int(initial_cents, "initial_cents", min_value=0)`.
3. Execute parameterized insert within a transaction:
   ```sql
   INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
   ```
   with `(account_id, initial_cents)`.
4. Catch `sqlite3.IntegrityError` (duplicate `account_id`), roll back if needed, and raise `ValueError(f"Account '{account_id}' already exists")`.
5. Commit the transaction and return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

#### `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id = _validate_identifier(account_id, "account_id")`.
2. Query `balance_cents = _fetch_account_balance(conn, account_id)`.
3. Return `AccountRecord(account_id=account_id, balance_cents=balance_cents)`.

#### `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. **Pre-transaction input validation** (no DB writes):
   - `tx_id = _validate_identifier(tx_id, "tx_id")`
   - `sender_id = _validate_identifier(sender_id, "sender_id")`
   - `recipient_id = _validate_identifier(recipient_id, "recipient_id")`
   - If `sender_id == recipient_id`, raise `ValueError("Cannot transfer to the same account")`.
   - `amount_cents = _validate_exact_int(amount_cents, "amount_cents", min_value=1)`.
2. **Atomic transaction execution**:
   - Track whether a transaction was already active (`managed_tx = not conn.in_transaction`). If `managed_tx`, execute `BEGIN IMMEDIATE`; otherwise use a `SAVEPOINT transfer_sp` so partial mutations are always rolled back cleanly on any failure.
   - Inside `try`:
     a. Check `tx_id` uniqueness: `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`. If a row exists, raise `ValueError(f"Transaction '{tx_id}' already exists")`.
     b. Fetch `sender_balance = _fetch_account_balance(conn, sender_id)`.
     c. Fetch `recipient_balance = _fetch_account_balance(conn, recipient_id)`.
     d. Check overdraft: if `sender_balance < amount_cents`, raise `ValueError(f"Insufficient funds in '{sender_id}': balance {sender_balance} < {amount_cents}")`.
     e. Compute exact new balances:
        - `new_sender_balance = sender_balance - amount_cents`
        - `new_recipient_balance = recipient_balance + amount_cents`
     f. Debit sender: `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_sender_balance, sender_id)`.
     g. Credit recipient: `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_recipient_balance, recipient_id)`.
     h. Record transfer: `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
     i. Commit (`conn.commit()` if `managed_tx`, else `RELEASE SAVEPOINT transfer_sp`).
   - On `sqlite3.IntegrityError as exc`:
     - Roll back (`conn.rollback()` if `managed_tx`, else `ROLLBACK TO SAVEPOINT transfer_sp; RELEASE SAVEPOINT transfer_sp`).
     - Raise `ValueError(f"Transfer failed integrity check: {exc}") from exc`.
   - On `Exception`:
     - Roll back (`conn.rollback()` if `managed_tx`, else `ROLLBACK TO SAVEPOINT transfer_sp; RELEASE SAVEPOINT transfer_sp`).
     - Re-raise the original exception.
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

## 5. Error Handling & Invariants

| Condition | Exception | DB State |
| :--- | :--- | :--- |
| Empty/whitespace `account_id` or `tx_id` | `ValueError` | Unchanged |
| `initial_cents < 0` or non-integer/`bool` | `ValueError` | Unchanged |
| Duplicate `account_id` on create | `ValueError` | Unchanged |
| Unknown `account_id` on lookup/transfer | `ValueError` | Unchanged |
| `amount_cents <= 0` or non-integer/`bool` | `ValueError` | Unchanged |
| `sender_id == recipient_id` | `ValueError` | Unchanged |
| Duplicate `tx_id` | `ValueError` | Unchanged |
| `sender.balance_cents < amount_cents` | `ValueError` | Unchanged |
| Mid-transaction SQLite error | `ValueError` or original error | Rolled back; total cents conserved |

### Conservation Invariant
Before and after every `transfer_cents` call (whether committed or rolled back), the sum of `balance_cents` across all rows in `accounts` remains strictly constant.

---

## 6. Testing Strategy (`tests/test_ledger_store.py`)

`pytest` unit tests using in-memory (`sqlite3.connect(":memory:")`) and temporary file-backed (`tmp_path`) databases will verify:
1. **Idempotent Schema Initialization**: Calling `init_ledger_schema` multiple times preserves existing accounts and transfers.
2. **Account Creation & Lookup**: Valid creation (`0` and positive cents), retrieval via `get_account`, rejection of empty/whitespace IDs, negative `initial_cents`, `bool`/`float` amounts, duplicate `account_id`, and unknown `account_id`.
3. **Atomic Transfers**:
   - Successful transfer updates both balances accurately and conserves total cents.
   - Rejection of `amount_cents <= 0` (0 and negative), self-transfers, duplicate `tx_id`, unknown sender, unknown recipient, and overdrafts with zero partial mutations.
   - Mid-transaction failure simulation (e.g., via SQLite trigger or constraint) confirming full rollback and cent conservation.
