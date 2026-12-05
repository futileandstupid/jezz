# Contributing to `jezz`

Contributions to `jezz` are governed under **Permit-and-Contract Engineering (`PCE`)** and self-hosted enforcement of the **Jezz Software Building Code (`JBC` Edition 1.3)**.

## 1. Engineering Methodology & Framing Rules

- **Invariants Over Unverified Prose:** Frame changes around falsifiable `DomainInvariant`s mapped to concrete AST/CST verification symbols and pairwise-disjoint `ModuleWriteScope`s—never Agile user stories or unverified prose task lists.
- **Verification Bifurcation & Mechanical Permit Lease:**
  - Open an integrity-hashed `ActiveWorkPermit` via `uv run jezz permit open . --mandate <mandate.json>` (entering `INSTRUMENT_RED` when production `.py`/`.ts`/`.tsx`/`.rs`/`.go` modules are owned), attest `RED` failure via `uv run jezz permit verify-red .` to unlock `SYNTHESIZE_GREEN`, and seal via `uv run jezz permit seal .`.
  - **Supervised Permit & Bot-Identity PR Governance:** In interactive `PreToolUse` sessions, `pce_open_permit`, `pce_seal_charter`, `jezz permit open`, `git add`, `git commit`, `git push`, `gh pr create`, `gh pr merge`, and `gh release create` require human `ASK` confirmation (and setting `JEZZ_PERMIT_HMAC_KEY` or `JEZZ_PERMIT_SUPERVISOR_LOCK=1` hard-`DENY`s in-band permit issuance). Autonomous agent PRs against `main` use a dedicated bot/GitHub App identity reviewed by a human maintainer (`required_approving_review_count = 1` via `futileandstupid/steward`), and tagged releases (`v*.*.*`) require reviewer approval on the `release` GitHub Environment.
  - **Defect Repair (`build_abductive_bugfix_graph`):** Author a deterministic reproduction test first and confirm failure against unmodified `main` prior to implementing the fix.
  - **Greenfield & Renovation (`build_greenfield_contract_first_graph`):** Define closed schemas (`extra="forbid"` / `.strict()`), runtime boundary guards (`@jezz_callable` / `@icontract`), and property-based `Hypothesis` suites upfront.
- **Standing Structural Invariants:**
  - Every production Python module under `src/jezz/**/*.py` must remain `<= 1,000` physical lines (`tests/test_track18_module_decomposition.py`).
  - Respect `JBC-COG-006` subpackage quotient acyclicity and compartment/package floorplate caps (`<= 35` modules per compartment, `<= 100` modules per package under `standard`).
  - Never hardcode host filesystem paths (`JBC-SEC-006`); derive all paths dynamically from `Path(__file__).resolve()`, `importlib.resources`, `tempfile` / `tmp_path`, or `ContainedPath.from_parts(anchor, rel)`.
  - If modifying `src/jezz/codes/codebook.py` or `codebook_articles.py`, regenerate `docs/jbc-codebook-reference.md` via `uv run python benchmarks/generate_codebook_docs.py`.

## 2. Local Environment Setup

Requires Python `>= 3.14`, [`uv`](https://docs.astral.sh/uv/), and Node.js `>= 22` (for `@jezz/blueprint`):

```bash
uv sync --locked --all-groups
uv run jezz init . --pre-commit
npm --prefix packages/jezz-blueprint ci
```

## 3. Mandatory Verification Gates Before Opening a Pull Request

Every pull request must pass all statutory, symbolic, static, and dynamic gates locally:

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy .
uv run jezz inspect . --final --gate-timeout 300
uv run jezz prove .
uv run jezz prove templates/python --require-deductive
uv run jezz prove . --symbol clamp_solver_timeout_ms --symbol compute_weighted_certified_score --require-deductive
uv run pytest --cov=jezz --cov-fail-under=92
npm --prefix packages/jezz-blueprint run typecheck && npm --prefix packages/jezz-blueprint test
```
