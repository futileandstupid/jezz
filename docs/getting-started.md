# Getting Started with `jezz` (`v0.9.2`)

`jezz` can be adopted incrementally across **Python (`.py`)**, **TypeScript (`.ts`/`.tsx`)**, **Rust (`.rs`)**, and **Go (`.go`)**—starting as a zero-config static/symbolic inspector in 30 seconds and scaling up to full 5-phase **Permit-and-Contract Engineering (`PCE`)**.

---

## Rung 1 — Zero-Config Inspection, Z3 Proofs, & CAD Blueprints (`30s`)

Run `jezz` directly against any repository via [`uvx`](https://docs.astral.sh/uv/) (requires Python `>=3.14`):

```bash
# 1. Inspect any Python, TypeScript, Rust, or Go codebase (add --final to run all 32 JBC v1.3 provisions including dynamic compiler/test gates)
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz inspect .
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz inspect . --final

# 2. Differential Occupancy Ratchet: gate only files modified on your PR/branch
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz inspect . --changed-since origin/main

# 3. Discharge @icontract / Pydantic / Zod / Rust / Go contracts via Z3 SMT (add --require-deductive on pure kernels/templates)
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz prove .

# 4. Render interactive Sheet A-1 (Floor Plan) <-> Sheet E-1 (Wiring Schematic) CAD HTML
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz blueprint . --write-html blueprint.html
```

### SLSA-Attested Release Wheels & `@jezz/blueprint` TypeScript Tarballs

Tagged GitHub Releases (`v*.*.*`) attach SLSA-attested Python wheels (`jezz-0.9.2-py3-none-any.whl`), source distributions (`jezz-0.9.2.tar.gz`), standalone `@jezz/blueprint` TypeScript CAD packages (`jezz-blueprint-0.9.2.tgz`), and `SHA256SUMS.txt` (with keyless PyPI OIDC Trusted Publishing gated on `ENABLE_PYPI_PUBLISH=true`):

```bash
# Run directly from a pre-built release wheel (or `uvx jezz==0.9.2 ...` once PyPI OIDC is enabled)
uvx --from https://github.com/futileandstupid/jezz/releases/download/v0.9.2/jezz-0.9.2-py3-none-any.whl jezz inspect .

# Install standalone @jezz/blueprint CAD renderer in TypeScript/Node.js (>=22)
npm install https://github.com/futileandstupid/jezz/releases/download/v0.9.2/jezz-blueprint-0.9.2.tgz

# Verify GitHub Actions SLSA build provenance on any downloaded release artifact
gh attestation verify jezz-0.9.2-py3-none-any.whl --repo futileandstupid/jezz
gh attestation verify jezz-blueprint-0.9.2.tgz --repo futileandstupid/jezz
```

---

## Rung 2 — Scaffold a Turnkey Starter Project (`Python`, `TypeScript`, `Rust`, `Go`)

Bootstrap a clean 2-room (`domain` + `gateway`) project pre-wired with closed wire schemas, a Z3-discharged postcondition, property-based tests, a sealed `blueprint.json` `LVS` netlist, and `.github/workflows/jbc-gate.yml`:

```bash
# Materialize Python, TypeScript, Rust, or Go starter locally
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz init my-service --scaffold typescript
cd my-service
npm install && npm run typecheck && npm test
```

Or click **Use this template** on GitHub:
- **Python (`3.14+`):** [`futileandstupid/jezz-template-python`](https://github.com/futileandstupid/jezz-template-python)
- **TypeScript (`strict` + `Zod`):** [`futileandstupid/jezz-template-typescript`](https://github.com/futileandstupid/jezz-template-typescript)
- **Rust (`Serde` + `Result`):** [`futileandstupid/jezz-template-rust`](https://github.com/futileandstupid/jezz-template-rust)
- **Go (`1.23+` + `quick.Check`):** [`futileandstupid/jezz-template-go`](https://github.com/futileandstupid/jezz-template-go)
- **Live PR Showcase:** [`futileandstupid/jezz-showcase`](https://github.com/futileandstupid/jezz-showcase)

---

## Rung 3 — Add the CI Gate (`action.yml`) & IDE MCP Server (`jezz mcp`)

### GitHub Actions Gate (`.github/workflows/jbc-gate.yml`)

```yaml
- name: Enforce Jezz JBC v1.3, Blueprint LVS, and Z3 Contract Proof Gate
  uses: futileandstupid/jezz@v0.9.2
  with:
    mode: ${{ github.event_name == 'pull_request' && 'both' || 'full' }}
    profile: "standard"             # standard | strict_internal
    blueprint-target: "blueprint.json"
    prove: "require-deductive"      # '' | check | require-deductive
```

### Non-Python Configuration (`jezz.toml`)

TypeScript, Rust, and Go repositories configure `jezz` natively via a root `jezz.toml` (no `pyproject.toml` needed):

```toml
[models]
default = "google:gemini-3.8-flash"
prompt_cache = "auto"

[gates]
timeout_sec = 120.0
```

### Interactive Coding-Agent Guardrails (Antigravity, Claude Code, Cursor, JetBrains)

Install the workspace-jailed `stdio` MCP server (`21` tools: `16` read-only statutory/Z3/CAD tools including `jbc_preview_source` and `jbc_prove_contracts` plus `5` `ActiveWorkPermit`, custom-code, and telemetry tools) along with `PreToolUse` (`jezz hook pre-tool`), `Stop` (`jezz hook stop`), and optional Git pre-commit lifecycle ratchets:

```bash
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz init . --pre-commit
```

---

## Rung 4 — Full 5-Phase `PCE` Charter, Synthesis, & Surgical Brownfield Renovation

```bash
# 1. Phase 0/I: Reality-probed 3-axis intake -> sealed ProjectCharter + phased permit queue
uv run jezz charter . \
  --title "Settlement Clearing Ledger" \
  --vision "Deterministic multi-party integer-cent clearing with SQLite persistence." \
  --interactive \
  --write-charter charter.json \
  --write-mandates-dir permits/

# 2. Execute greenfield synthesis or --plan-only dry run
uv run jezz run . --mandate permits/01_MND-CHARTER-01.json --progress

# 3. Renovate a scoped slice of a legacy codebase without rewriting untouched legacy modules
uv run jezz renovate . --ratchet --prompt "Eliminate JBC violations in src/payments/wire.ts" --write-dossier dossier.json

# 4. Independently verify the dual-digest SHA-256 + Z3 CertificateOfOccupancy seal
uv run jezz audit dossier.json --repo .
```

Explore [`examples/`](https://github.com/futileandstupid/jezz/tree/main/examples) next for hands-on walkthroughs of `RED_TAG` remediation, `BlueprintGraph` `LVS` faults, expiring `CodeVariance` waivers, and tamper-evident `EngineeringDossier` seals.
