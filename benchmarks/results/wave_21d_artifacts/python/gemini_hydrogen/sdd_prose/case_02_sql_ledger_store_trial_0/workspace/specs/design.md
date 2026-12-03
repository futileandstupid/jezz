# design.md
# Architecture & Design: `ledger_store` SQLite Ledger Package

## 1. Overview & Architectural Principles
The `ledger_store` package implements a type-safe, transactional SQLite-backed ledger for integer-cent account balances and atomic peer-to-peer transfers.

Key design invariants:
- **Exact Integer Arithmetic (Article III):** All monetary amounts and balances are represented and computed strictly as Python `int` (explicitly rejecting `bool` and `float`) and stored in SQLite `INTEGER` columns. Total cents across accounts are strictly conserved on every transfer.
- **Parameterized SQL & Input Containment (Article IV):** Every SQL statement uses `?` placeholders. Pydantic models use `ConfigDict(extra="forbid")` to reject unexpected fields.
- **Atomic Transactions & Descriptive Errors (Article V):** All invalid inputs, unknown accounts, overdrafts, and duplicate `tx_id` submissions raise `ValueError` with zero partial database mutations.
- **Cohesive Module Separation (Article VI):** Data contracts reside in `contracts.py`, persistence and transaction logic reside in `repository.py`, and `__init__.py` exposes the public API.

---

## 2. Module Architecture & Package Layout

```
src/
  ledger_store/
    __init__.py       # Public API re-exports (__all__)
    contracts.py      # Pydantic BaseModel data contracts
    repository.py     # SQLite schema, validation helpers, and ledger operations
tests/
  test_ledger_store.py  # pytest unit & integration tests
```

### 2.1 `src/ledger_store/__init__.py`
Re-exports the public contracts and repository functions:
- `AccountRecord`
- `TransferReceipt`
- `init_ledger_schema`
- `create_account`
- `get_account`
- `transfer_cents`

Defines `__all__` explicitly.

---

## 3. Data Contracts (`src/ledger_store/contracts.py`)

Both models inherit from `pydantic.BaseModel` with `model_config = ConfigDict(extra="forbid", strict=True)` (or strict integer/string validation) so unexpected fields and non-exact types (such as `float` or `bool` for cent fields) are rejected.

```python
from pydantic import BaseModel, ConfigDict, Field


class AccountRecord(BaseModel):
    """Immutable snapshot of a ledger account balance in integer cents."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    account_id: str = Field(min_length=1)
    balance_cents: int = Field(ge=0)


class TransferReceipt(BaseModel):
    """Receipt returned upon successful atomic cent transfer."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    tx_id: str = Field(min_length=1)
    sender_balance_cents: int = Field(ge=0)
    recipient_balance_cents: int = Field(ge=0)
    amount_cents: int = Field(gt=0)
```

---

## 4. Database Schema Design

`init_ledger_schema(conn: sqlite3.Connection) -> None` creates two tables idempotently using `CREATE TABLE IF NOT EXISTS`:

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

### Schema Design Notes
- `accounts.account_id` is `TEXT PRIMARY KEY`, enforcing uniqueness at the storage layer.
- `accounts.balance_cents` uses `INTEGER NOT NULL CHECK (balance_cents >= 0)` to prevent negative balances at both application and database levels.
- `transfers.tx_id` is `TEXT PRIMARY KEY`, guaranteeing idempotency/uniqueness of transaction IDs.
- `transfers.amount_cents` uses `INTEGER NOT NULL CHECK (amount_cents > 0)` to enforce strictly positive transfers.

---

## 5. Repository API & Algorithms (`src/ledger_store/repository.py`)

### 5.1 Shared Validation Helpers
To avoid duplicated validation logic (Article VI):

```python
def _require_non_empty_id(value: str, field_name: str) -> str:
    """Validate that an identifier is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_exact_int(value: int, field_name: str, *, min_value: int) -> int:
    """Validate that a monetary cent value is an exact int >= min_value (rejecting bool/float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an exact int")
    if value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {value}")
    return value
```

### 5.2 Transaction Management Helper
To guarantee atomicity regardless of the caller's `sqlite3.Connection.isolation_level` (e.g., default vs. autocommit `None`), a small context-manager helper manages an atomic unit of work:

```python
@contextmanager
def _atomic_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block atomically using BEGIN IMMEDIATE or a SAVEPOINT."""
    if conn.in_transaction:
        savepoint = "_ledger_tx_sp"
        conn.execute(f"SAVEPOINT {savepoint}")
        try:
            yield
        except Exception:
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            conn.rollback()
            raise
        conn.commit()
```

### 5.3 Public Function Signatures & Behavior

#### `init_ledger_schema(conn: sqlite3.Connection) -> None`
- Executes `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)` inside `_atomic_transaction(conn)`.
- Safe to call multiple times; preserves existing rows.

#### `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id = _require_non_empty_id(account_id, "account_id")`.
2. Validate `initial_cents = _require_exact_int(initial_cents, "initial_cents", min_value=0)`.
3. Inside `_atomic_transaction(conn)`:
   - Execute `INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)` with `(account_id, initial_cents)`.
   - Catch `sqlite3.IntegrityError` and raise `ValueError(f"Account already exists: {account_id}") from exc`.
4. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

#### `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id = _require_non_empty_id(account_id, "account_id")`.
2. Execute `SELECT account_id, balance_cents FROM accounts WHERE account_id = ?` with `(account_id,)`.
3. If `row is None`, raise `ValueError(f"Account not found: {account_id}")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

#### `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. Validate inputs before touching the database:
   - `tx_id = _require_non_empty_id(tx_id, "tx_id")`
   - `sender_id = _require_non_empty_id(sender_id, "sender_id")`
   - `recipient_id = _require_non_empty_id(recipient_id, "recipient_id")`
   - If `sender_id == recipient_id`: raise `ValueError("sender_id and recipient_id must be distinct")`.
   - `amount_cents = _require_exact_int(amount_cents, "amount_cents", min_value=1)`.
2. Inside `_atomic_transaction(conn)`:
   - Query sender balance: `SELECT balance_cents FROM accounts WHERE account_id = ?` for `(sender_id,)`. If missing, raise `ValueError(f"Sender account not found: {sender_id}")`.
   - Query recipient balance: `SELECT balance_cents FROM accounts WHERE account_id = ?` for `(recipient_id,)`. If missing, raise `ValueError(f"Recipient account not found: {recipient_id}")`.
   - Check overdraft: if `sender_balance < amount_cents`, raise `ValueError("Insufficient funds for transfer")`.
   - Compute exact integer balances:
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
   - Insert transfer record first (or within the same atomic block): `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)`.
     - Catch `sqlite3.IntegrityError` (duplicate `tx_id`) and raise `ValueError(f"Duplicate transaction ID: {tx_id}") from exc`.
   - Update sender: `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_sender_balance, sender_id)`.
   - Update recipient: `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_recipient_balance, recipient_id)`.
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

## 6. Error-Handling Matrix

| Condition | Function(s) | Exception | DB Side Effects |
| --- | --- | --- | --- |
| Empty/whitespace ID (`account_id`, `tx_id`, `sender_id`, `recipient_id`) | `create_account`, `get_account`, `transfer_cents` | `ValueError` | None |
| Non-int or `bool` cent argument | `create_account`, `transfer_cents` | `ValueError` | None |
| `initial_cents < 0` | `create_account` | `ValueError` | None |
| Duplicate `account_id` | `create_account` | `ValueError` | Rolled back; existing row untouched |
| Unknown `account_id` | `get_account` | `ValueError` | None |
| `amount_cents <= 0` | `transfer_cents` | `ValueError` | None |
| `sender_id == recipient_id` | `transfer_cents` | `ValueError` | None |
| Unknown `sender_id` or `recipient_id` | `transfer_cents` | `ValueError` | Rolled back; zero mutations |
| `amount_cents > sender_balance` (overdraft) | `transfer_cents` | `ValueError` | Rolled back; zero mutations |
| Duplicate `tx_id` | `transfer_cents` | `ValueError` | Rolled back; zero mutations |

---

## 7. Verification Strategy (`tests/test_ledger_store.py`)

`pytest` suite using an in-memory (`sqlite3.connect(":memory:")`) or temporary file SQLite connection per test:
1. **Idempotent Schema Initialization (REQ-1):** Call `init_ledger_schema` multiple times; verify tables exist and pre-existing rows survive.
2. **Account Creation & Retrieval (REQ-2, REQ-3, REQ-4):** Create accounts with `0` and positive integer cents; retrieve via `get_account`; assert `ValueError` on empty/whitespace IDs, negative `initial_cents`, `bool`/`float` amounts, duplicate `account_id`, and unknown `account_id`.
3. **Atomic Transfer & Conservation (REQ-5, REQ-6, REQ-7, REQ-8):** Execute valid transfer and verify `TransferReceipt` fields, updated balances via `get_account`, and conservation of total cents.
4. **Transfer Rejection & Rollback (REQ-5, REQ-6):** Verify `ValueError` and unchanged balances on `amount_cents <= 0`, `sender_id == recipient_id`, unknown sender, unknown recipient, duplicate `tx_id`, and overdraft (`amount_cents > sender_balance`).
5. **Contract Strictness (Article II & IV):** Verify `AccountRecord` and `TransferReceipt` reject unexpected extra fields (`extra="forbid"`).
