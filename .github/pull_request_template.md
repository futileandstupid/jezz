## Mandate & Authorized Write Scope

- **Objective:**
- **Modified Compartments / Files:**

## Falsifiable Domain Invariants

| Invariant ID | Statutory / Domain Statement | Verification Symbol (Test / Proof) |
| :--- | :--- | :--- |
| `INV-001` | | |

## Verification Ledger

Provide local execution status or output summaries for the applicable gates:

- **`uv run jezz inspect . --final --gate-timeout 600`:**
- **`uv run jezz prove .` (and `--symbol <pure_fn> --require-deductive` / `templates/*`):**
- **`uv run ruff check . && uv run ruff format --check .`:**
- **`uv run mypy .`:**
- **`uv run pytest --cov=jezz --cov-fail-under=92`:**
- **`npm --prefix packages/jezz-blueprint run typecheck && npm --prefix packages/jezz-blueprint test` (if CAD touched):**
