# design.md
# Design: `ledger_store` SQLite Ledger Package

## 1. Architecture & Package Layout

The `ledger_store` package targets **Python 3.14** and implements an atomic, integer-cent SQLite ledger with strict Pydantic v2 data contracts and parameterized SQL queries (`?`).

### File Layout

- `src/ledger_store/contracts.py` — Pure data-contract module defining `AccountRecord` and `TransferReceipt` using `pydantic.BaseModel`.
- `src/ledger_store/repository.py` — Persistence and transaction-orchestration module exposing `init_ledger_schema`, `create_account`, `get_account`, and `transfer_cents` over `sqlite3.Connection`.
- `tests/test_ledger_store.py` — `pytest` unit test suite verifying schema idempotency, account lifecycle, atomic transfers, cent conservation, and all error/edge cases.

### Dependency Direction

```text
tests/test_ledger_store.py
        │
        ▼
src/ledger_store/repository.py  ──▶  sqlite3 (stdlib)
        │
        ▼
src/ledger_store/contracts.py   ──▶  pydantic
```

`contracts.py` has no dependency on `sqlite3` or `repository.py`. `repository.py` depends on `contracts.py` and `sqlite3`.

---

## 2. Public Types & Function Signatures

### `src/ledger_store/contracts.py`

Both models configure `ConfigDict(extra="forbid", strict=True)` so unexpected JSON/dict fields are rejected (Article IV) and `float` or `bool` values cannot coerce into `int` cent fields (Article III).

```python
from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Immutable-style snapshot of a ledger account balance in exact integer cents."""

    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Receipt returned after an atomic cent transfer between two distinct accounts."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

### `src/ledger_store/repository.py`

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

All monetary quantities are stored as SQLite `INTEGER` and constrained with `CHECK` clauses as a defense-in-depth invariant alongside application validation.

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

### Schema Properties

- **Idempotency (REQ-01, REQ-02):** `CREATE TABLE IF NOT EXISTS` ensures repeated calls to `init_ledger_schema(conn)` succeed without altering or deleting existing rows.
- **Primary Keys:** `accounts.account_id` and `transfers.tx_id` enforce uniqueness at the storage layer.
- **Parameterization (Article IV):** All runtime queries use `?` placeholders; no string interpolation or formatting is used for SQL values.

---

## 4. Validation & Transaction Helpers

To keep `repository.py` cohesive and avoid duplicated validation or transaction boilerplate (Article VI), internal helpers handle input validation and atomic savepoints:

1. `_validate_non_empty_id(value: str, field_name: str) -> str`
   - Rejects non-`str` values or empty/whitespace-only strings (`not isinstance(value, str) or not value.strip()`) by raising `ValueError`.
   - Returns `value` unchanged (preserving exact caller-supplied identifier).

2. `_validate_exact_int(value: int, field_name: str, *, allow_zero: bool) -> int`
   - Rejects `bool` (`isinstance(value, bool)`) and non-`int` types such as `float` (`not isinstance(value, int)`) by raising `ValueError` (Article III).
   - If `allow_zero` is `True`, requires `value >= 0`; otherwise requires `value > 0`. Raises `ValueError` on violation.

3. `_atomic_unit(conn: sqlite3.Connection)` (context manager)
   - Uses an explicit `SAVEPOINT` (`SAVEPOINT ledger_op` / `RELEASE SAVEPOINT ledger_op` on success / `ROLLBACK TO SAVEPOINT ledger_op` + `RELEASE SAVEPOINT ledger_op` on exception) when `conn.in_transaction` is `True`, or `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` when not already in a transaction.
   - Guarantees atomic commit or full rollback regardless of whether the caller opened `sqlite3.connect(...)` with default `isolation_level=""` or `isolation_level=None`.
   - If `conn.in_transaction` was `False` before entering, commits on clean exit so persisted state is immediately durable.

---

## 5. Module Algorithms

### `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)` inside `_atomic_unit(conn)`.
2. Return `None`.

### `create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> AccountRecord`
1. Validate `account_id = _validate_non_empty_id(account_id, "account_id")`.
2. Validate `initial_cents = _validate_exact_int(initial_cents, "initial_cents", allow_zero=True)`.
3. Inside `_atomic_unit(conn)`, execute:
   ```sql
   INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
   ```
   with `(account_id, initial_cents)`.
4. Catch `sqlite3.IntegrityError` (duplicate `account_id`), allow `_atomic_unit` to roll back, and raise `ValueError(f"Account already exists: {account_id!r}")`.
5. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### `get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord`
1. Validate `account_id = _validate_non_empty_id(account_id, "account_id")`.
2. Execute:
   ```sql
   SELECT account_id, balance_cents FROM accounts WHERE account_id = ?
   ```
   with `(account_id,)`.
3. Fetch one row (`cursor.fetchone()`). If `row is None`, raise `ValueError(f"Account not found: {account_id!r}")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

### `transfer_cents(conn: sqlite3.Connection, tx_id: str, sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt`
1. Validate inputs before touching the database:
   - `tx_id = _validate_non_empty_id(tx_id, "tx_id")`
   - `sender_id = _validate_non_empty_id(sender_id, "sender_id")`
   - `recipient_id = _validate_non_empty_id(recipient_id, "recipient_id")`
   - `amount_cents = _validate_exact_int(amount_cents, "amount_cents", allow_zero=False)`
   - If `sender_id == recipient_id`, raise `ValueError("Self-transfers are not permitted")` (REQ-11).
2. Enter `_atomic_unit(conn)`:
   - **Idempotency check (REQ-13):** Query `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`. If a row exists, raise `ValueError(f"Duplicate transaction ID: {tx_id!r}")`.
   - **Account lookup (REQ-12):** Query `SELECT balance_cents FROM accounts WHERE account_id = ?` for `sender_id` and `recipient_id`. If either returns `None`, raise `ValueError` identifying the missing account.
   - **Overdraft check (REQ-14):** Let `sender_balance: int` and `recipient_balance: int` be the fetched integer balances. If `sender_balance < amount_cents`, raise `ValueError` (insufficient funds).
   - **Exact integer arithmetic (REQ-15):**
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
     (Total cents conserved: `new_sender_balance + new_recipient_balance == sender_balance + recipient_balance`.)
   - **Atomic mutations (REQ-09):**
     1. `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_sender_balance, sender_id)`.
     2. `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` with `(new_recipient_balance, recipient_id)`.
     3. `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
   - If `sqlite3.IntegrityError` occurs (e.g., concurrent duplicate `tx_id`), roll back via `_atomic_unit` and raise `ValueError`.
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

## 6. Error-Handling Behavior

All domain and validation errors raise descriptive `ValueError` instances without silent exception swallowing (Article V). Any failure inside `_atomic_unit` rolls back all SQLite writes for that operation.

| Condition | Requirement | Exception | Database Impact |
| --- | --- | --- | --- |
| Empty or whitespace-only `account_id` / `tx_id` / `sender_id` / `recipient_id` | REQ-04, REQ-08, REQ-10 | `ValueError` | No writes executed |
| Non-`int` (`float`, `bool`, etc.) monetary argument | REQ-15, Art. III | `ValueError` | No writes executed |
| `initial_cents < 0` in `create_account` | REQ-05 | `ValueError` | No row inserted |
| Duplicate `account_id` in `create_account` | REQ-06 | `ValueError` | Existing row unchanged |
| Unknown `account_id` in `get_account` | REQ-08 | `ValueError` | Read-only |
| `amount_cents <= 0` in `transfer_cents` | REQ-10 | `ValueError` | No tables mutated |
| `sender_id == recipient_id` in `transfer_cents` | REQ-11 | `ValueError` | No tables mutated |
| Unknown `sender_id` or `recipient_id` in `transfer_cents` | REQ-12 | `ValueError` | No tables mutated |
| Duplicate `tx_id` in `transfer_cents` | REQ-13 | `ValueError` | Balances and `transfers` unchanged |
| `amount_cents > sender_balance` (overdraft) | REQ-14 | `ValueError` | Rolled back; balances and `transfers` unchanged |
| Unexpected extra fields on `AccountRecord` / `TransferReceipt` | Art. IV | `pydantic.ValidationError` | N/A |

---

## 7. Verification Strategy (`tests/test_ledger_store.py`)

Unit tests use `pytest` with in-memory (`:memory:`) or `tmp_path` SQLite connections:

1. **Schema Idempotency (REQ-01, REQ-02):** Call `init_ledger_schema` twice; insert an account, call `init_ledger_schema` again, and verify the existing account and balance are preserved.
2. **Account Creation & Retrieval (REQ-03..REQ-08):** Create accounts with `0` and positive cent balances; verify `get_account` returns exact `AccountRecord`; assert `ValueError` for `""`, `"   "`, `-1`, `12.5` (`float`), `True` (`bool`), duplicate `account_id`, and unknown `account_id`.
3. **Valid Atomic Transfer & Cent Conservation (REQ-09, REQ-15):** Transfer between two accounts, verify `TransferReceipt` fields, verify updated `get_account` balances, and assert total cents across all accounts remain invariant.
4. **Invalid Transfer Rejections & Rollback (REQ-10..REQ-14):** Test `amount_cents <= 0` (`0`, `-5`), `float`/`bool` amounts, empty/whitespace `tx_id`, self-transfer (`sender_id == recipient_id`), unknown sender, unknown recipient, duplicate `tx_id`, and overdraft (`amount_cents > balance_cents`). After every failing call, assert both account balances and the `transfers` table are unchanged.
5. **Contract Strictness (Article IV):** Verify `AccountRecord` and `TransferReceipt` reject unexpected extra fields and `float` values.
