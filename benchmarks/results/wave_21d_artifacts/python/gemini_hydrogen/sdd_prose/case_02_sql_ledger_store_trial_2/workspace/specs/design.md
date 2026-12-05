# design.md
# Architecture & Design: SQLite Ledger Store (`ledger_store`)

## 1. Overview & Architectural Principles

The `ledger_store` package implements a deterministic, ACID-compliant financial ledger backed by SQLite (`sqlite3`) targeting Python 3.14 and Pydantic v2.

### Core Invariants
- **Exact Integer Arithmetic (Article III):** All monetary quantities are represented and computed exclusively as Python `int` values in cents. `float` values and `bool` values (a subclass of `int` in Python) are explicitly rejected at validation boundaries.
- **Parameterized SQL (Article IV):** Every SQL statement uses positional `?` placeholders; string interpolation of user-supplied values into SQL is strictly prohibited.
- **Atomic Conservation of Funds:** Transfers execute inside a single SQLite transaction (`BEGIN IMMEDIATE` ... `COMMIT` / `ROLLBACK`), guaranteeing that total cents across all accounts are conserved and failed transfers leave zero partial mutations.
- **Cohesive Separation (Article VI):** Data contracts live in `contracts.py`; persistence, schema DDL, and transactional logic live in `repository.py`.

### Package & File Layout
- `src/ledger_store/__init__.py` — Public package exports (`AccountRecord`, `TransferReceipt`, `init_ledger_schema`, `create_account`, `get_account`, `transfer_cents`).
- `src/ledger_store/contracts.py` — Pydantic v2 models (`AccountRecord`, `TransferReceipt`).
- `src/ledger_store/repository.py` — SQLite schema initialization, input validation helpers, and repository CRUD/transfer functions.
- `tests/test_ledger_store.py` — `pytest` unit test suite covering normal flows, edge cases, and rollback behavior.

---

## 2. Database Schema Design

`init_ledger_schema(conn)` creates two tables idempotently using `CREATE TABLE IF NOT EXISTS`:

```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY CHECK (length(trim(account_id)) > 0),
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    tx_id TEXT PRIMARY KEY CHECK (length(trim(tx_id)) > 0),
    sender_id TEXT NOT NULL REFERENCES accounts(account_id),
    recipient_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    CHECK (sender_id <> recipient_id)
);
```

### Schema Notes
- `accounts.account_id` and `transfers.tx_id` are `PRIMARY KEY`s, providing automatic unique B-tree indexes for O(log N) lookups and database-level uniqueness enforcement.
- `CHECK` constraints act as defense-in-depth alongside application-level validation.

---

## 3. Public Contracts & Type Definitions

### `src/ledger_store/contracts.py`

```python
from pydantic import BaseModel, ConfigDict


class AccountRecord(BaseModel):
    """Immutable representation of a ledger account and its cent balance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: str
    balance_cents: int


class TransferReceipt(BaseModel):
    """Receipt returned after an atomic cent transfer completes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tx_id: str
    sender_balance_cents: int
    recipient_balance_cents: int
    amount_cents: int
```

- `extra="forbid"` rejects unexpected fields when deserializing or constructing models from external payloads (Article IV).
- `frozen=True` ensures returned records cannot be mutated accidentally after retrieval.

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

---

## 4. Algorithms & Internal Helpers

### 4.1 Input Validation Helpers

1. `_validate_identifier(value: str, field_name: str) -> str`
   - Verifies `isinstance(value, str)` and `value.strip() != ""`.
   - Raises `ValueError(f"{field_name} must be a non-empty string")` on failure.
   - Returns `value` unmodified (preserving exact identifier characters while rejecting empty/whitespace-only IDs).

2. `_validate_exact_int(value: int, field_name: str) -> int`
   - Verifies `isinstance(value, int) and not isinstance(value, bool)`.
   - Rejects `float`, `bool`, or non-integer types with `ValueError(f"{field_name} must be an exact integer")`.
   - Returns `value`.

### 4.2 `init_ledger_schema(conn: sqlite3.Connection) -> None`
1. Execute `CREATE TABLE IF NOT EXISTS accounts (...)` and `CREATE TABLE IF NOT EXISTS transfers (...)` within a transaction (`with conn:`).
2. Repeated calls are no-ops and preserve all existing data.

### 4.3 `create_account(conn, account_id, initial_cents) -> AccountRecord`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")`.
2. Validate `initial_cents` via `_validate_exact_int(initial_cents, "initial_cents")` and assert `initial_cents >= 0` (else raise `ValueError("initial_cents must be non-negative")`).
3. Inside `with conn:`, execute:
   ```sql
   INSERT INTO accounts (account_id, balance_cents) VALUES (?, ?)
   ```
   with `(account_id, initial_cents)`.
4. Catch `sqlite3.IntegrityError` (duplicate `account_id`) and raise `ValueError(f"Account '{account_id}' already exists") from exc`.
5. Return `AccountRecord(account_id=account_id, balance_cents=initial_cents)`.

### 4.4 `get_account(conn, account_id) -> AccountRecord`
1. Validate `account_id` via `_validate_identifier(account_id, "account_id")`.
2. Execute:
   ```sql
   SELECT account_id, balance_cents FROM accounts WHERE account_id = ?
   ```
   with `(account_id,)` and call `fetchone()`.
3. If row is `None`, raise `ValueError(f"Account '{account_id}' does not exist")`.
4. Return `AccountRecord(account_id=row[0], balance_cents=row[1])`.

### 4.5 `transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents) -> TransferReceipt`

1. **Pre-Transaction Validation (Zero DB Mutation):**
   - `_validate_identifier(tx_id, "tx_id")`
   - `_validate_identifier(sender_id, "sender_id")`
   - `_validate_identifier(recipient_id, "recipient_id")`
   - If `sender_id == recipient_id`, raise `ValueError("sender_id and recipient_id must be distinct")`.
   - `_validate_exact_int(amount_cents, "amount_cents")`; if `amount_cents <= 0`, raise `ValueError("amount_cents must be positive")`.

2. **Atomic Transaction Execution:**
   - Begin an immediate write transaction if not already in one (`conn.execute("BEGIN IMMEDIATE")`), tracking whether this call owns the transaction.
   - **Idempotency / Duplicate Check:** Query `SELECT 1 FROM transfers WHERE tx_id = ?` with `(tx_id,)`. If a row exists, roll back and raise `ValueError(f"Transfer '{tx_id}' already exists")`.
   - **Account Existence & Balance Lookup:**
     - Query `SELECT balance_cents FROM accounts WHERE account_id = ?` for `sender_id`. If `None`, roll back and raise `ValueError(f"Sender account '{sender_id}' does not exist")`.
     - Query `SELECT balance_cents FROM accounts WHERE account_id = ?` for `recipient_id`. If `None`, roll back and raise `ValueError(f"Recipient account '{recipient_id}' does not exist")`.
   - **Overdraft Guard:**
     - If `sender_balance < amount_cents`, roll back and raise `ValueError(f"Insufficient funds in '{sender_id}': balance={sender_balance}, requested={amount_cents}")`.
   - **Exact Integer Balance Update:**
     - `new_sender_balance = sender_balance - amount_cents`
     - `new_recipient_balance = recipient_balance + amount_cents`
     - Execute `UPDATE accounts SET balance_cents = ? WHERE account_id = ?` for `(new_sender_balance, sender_id)` and `(new_recipient_balance, recipient_id)`.
   - **Transfer Audit Record:**
     - Execute `INSERT INTO transfers (tx_id, sender_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)` with `(tx_id, sender_id, recipient_id, amount_cents)`.
   - **Commit:** If this call started the transaction, execute `conn.commit()`.
   - Return `TransferReceipt(tx_id=tx_id, sender_balance_cents=new_sender_balance, recipient_balance_cents=new_recipient_balance, amount_cents=amount_cents)`.

---

## 5. Error Handling & Rollback Guarantees

| Condition | Exception Raised | Database State |
| :--- | :--- | :--- |
| Empty/whitespace `account_id` or `tx_id` | `ValueError` | Unchanged |
| Non-int / `bool` / `float` monetary argument | `ValueError` | Unchanged |
| `initial_cents < 0` or `amount_cents <= 0` | `ValueError` | Unchanged |
| Duplicate `account_id` or `tx_id` | `ValueError` | Unchanged |
| Unknown `account_id`, `sender_id`, or `recipient_id` | `ValueError` | Unchanged |
| `sender_id == recipient_id` | `ValueError` | Unchanged |
| `sender_balance < amount_cents` (overdraft) | `ValueError` | Unchanged |
| Unexpected `sqlite3.Error` or `Exception` during transfer | Propagated with descriptive message (`RuntimeError` or original `sqlite3.Error`) | Rolled back via `conn.rollback()`; zero partial mutations |

---

## 6. Verification Strategy (`tests/test_ledger_store.py`)

- **Schema Idempotency (REQ-01):** Call `init_ledger_schema(conn)` twice on `:memory:` and file-backed connections; verify tables exist and existing rows survive.
- **Account Lifecycle (REQ-04..REQ-09):** Create accounts with `0` and positive cents, retrieve them, and verify `ValueError` on empty/whitespace IDs, negative balances, `float`/`bool` inputs, duplicate IDs, and unknown lookups.
- **Atomic Transfers (REQ-10..REQ-16):** Verify exact cent conservation across transfers, `TransferReceipt` fields, and `ValueError` with unchanged balances for empty `tx_id`, `amount_cents <= 0`, self-transfers, missing sender/recipient, overdrafts, and duplicate `tx_id`.
- **Unexpected Error Rollback (REQ-17):** Simulate a mid-transfer SQLite failure (e.g., via a SQLite trigger or mocked/dropped table after debit) and assert `conn` rolls back the sender debit so no partial mutation persists.
