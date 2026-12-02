# `jezz` Empirical Reproducibility Guide (`$0` Static Audits & Budgeted Live A/B Suites)

Every empirical table reported in [`docs/whitepaper.md`](../docs/whitepaper.md) can be reproduced independently across three escalating cost tiers.

---

## Level 0 — Offline Telemetry, Self-Hosted `JBC` v1.3, & Z3 Proof Reproduction (`$0` / `< 15s`)

Requires zero API keys and zero network calls once dependencies are synced:

```bash
# 1. Verify published claims against committed raw Wave 21B ProviderMatrixComparison JSONs + archived tables
uv run python benchmarks/verify_published_claims.py

# 2. Verify jezz's own repository against all 30 static JBC Edition 1.3 provisions (or add --final for all 32)
uv run jezz inspect .

# 3. Verify Z3 contract non-vacuity across all 204 repo obligations (17 PROVED_DEDUCTIVE, 133 SCHEMA_NON_VACUOUS, 0 vacuous) + starter templates
uv run jezz prove .
uv run jezz prove . --symbol extract_secret_scheme --require-deductive
uv run jezz prove . --symbol compute_cache_hit_ratio --require-deductive
uv run jezz prove templates/python --require-deductive

# 4. Verify all four polyglot starter templates (Python, TypeScript, Rust, Go)
uv run pytest tests/test_track28_polyglot_templates.py tests/test_track29_repro_and_examples.py
```

### Raw Machine-Emitted `Wave 21B` Artifacts & Audit Errata (`Wave 21A -> Wave 21B`)
- **Committed Machine-Emitted `ProviderMatrixComparison` JSONs (`Wave 21B`, `N = 48` Across All `4` Languages):** [`results/wave_21b_python.json`](results/wave_21b_python.json), [`results/wave_21b_typescript.json`](results/wave_21b_typescript.json), [`results/wave_21b_rust.json`](results/wave_21b_rust.json), and [`results/wave_21b_go.json`](results/wave_21b_go.json) contain the unedited `ProviderMatrixComparison` outputs (`ArmRunOutcome` per-case records, `OracleSuiteVerdict` logs, token/cache counters, and `pydantic_evals` diff tables) from **`48` live builds (`24` Python + `8` TypeScript + `8` Rust + `8` Go)** across `claude_sonnet` and `claude_tiered`. [`verify_published_claims.py`](verify_published_claims.py) deserializes all four raw JSON artifacts via `ProviderMatrixComparison.model_validate_json(...)`, recomputes `summarize_arm_outcomes(...)` over every raw case outcome to detect summary or denominator tampering, and audits all `62` published metrics in [`published_metrics.json`](published_metrics.json) (`$0` offline).
- **Verified Effect of Prompt-Invariant Parity Across All 4 Languages (`Wave 21A` vs. `Wave 21B`):** Post-`v0.6.1` third-party code review identified that in `Wave 21A`, `case_rs_01_bps_split`, `case_rs_02_escrow_fsm`, and `case_go_01_bps_split` omitted explicit `+1` prefix remainder and duplicate `event_id -> Ok(ledger.clone())` replay rules from `task.prompt` (Control `SDD`) while including them in `task.mandate.invariants` (Treatment `PCE`). Enforcing full behavioral parity across `src/jezz/evals/tasks.py` and `src/jezz/evals/polyglot_tasks.py` and executing `48` live builds (`Wave 21B`) confirmed that diagnosis while isolating methodology-neutral differences: Control `SDD` held-out oracle pass reached `24/24` (`100%`), yet failed static typechecking on **`7/24` (`29.2%` overall; `7/12` = `58.3%` `mypy --strict` failure on Python)** and shipped `2/24` broken self-test suites (`4/24` = `16.7%` `JBC` v1.3 occupiable; `0/12` on Python with `188` violations / `12` `LIFE_SAFETY`). Meanwhile, `jezz` `PCE` certified **`23/24` (`95.8%`) overall**—including **`12/12` (`100%`) on Python** and **`12/12` (`100%`) on `claude_tiered` across all 4 languages** (`1` uniform `claude_sonnet` Go build failed closed via `4` `BHV-20 REVERT` rollbacks leaving `0` uncertified lines)—with **`-41.1%` overall (`-57.7%` tiered) fewer output tokens**, **`-9.3%` lower tiered billed input (`60.4%` cache hit ratio)**, **`-49.6%` overall (`-61.7%` tiered) lower latency**, and **`13.6x` (`17.0x` tiered) specification compression**.
- **Neutral vs. Statutory Endpoints:** `jezz benchmark` reports **Methodology-Neutral Correctness & Cost** (compiler/strict typecheck pass rate, self-test pass rate, held-out property/fuzz oracle survival, token usage, and wall-clock latency) separately from **`JBC` v1.3 Statutory Conformance** (`jezz`'s own codebook rules such as `@jezz_callable`, `LoopBudget`, and `<= 1` `elif`).

---

## Level 1 — External Open-Source Brownfield Corpus Reproduction (`$0` LLM Cost / Git Network Only)

[`brownfield_corpus.lock.json`](brownfield_corpus.lock.json) pins exact Git repository URLs and immutable 40-character commit SHAs for all `8` external open-source repositories audited in Tracks 2, 8, and 11 (`1,820` units / `598,308` LOC / `1,205` `LIFE_SAFETY` findings under `JBC` v1.3). [`reproduce_brownfield.py`](reproduce_brownfield.py) shallow-clones each pinned commit into an ephemeral `tempfile` directory (`JBC-SEC-006`) and executes `BuildingInspector` + `WorkspaceAstGraph`:

```bash
# Fast smoke tier (~8s): go-chi/chi @ c64ed7d663 + spf13/cobra @ adbc881390 (126 Go units)
uv run python benchmarks/reproduce_brownfield.py --tier smoke

# Core polyglot tier (~45s): 6 TypeScript, Rust, & Go repos (1,110 units / 301,177 LOC)
uv run python benchmarks/reproduce_brownfield.py --tier core

# Full tier (~90s): adds github/spec-kit @ a55782f1f1 (700 Python units / 294,370 LOC) & AWS Kiro sample
uv run python benchmarks/reproduce_brownfield.py --tier full
```

Air-gapped checkouts can also be supplied without network access via `--local-checkout <id>=<dir>`.

---

## Level 2 — Live Controlled SDD-vs-`PCE` A/B Benchmark Suites (`jezz benchmark`)

Live head-to-head trials pit **Control Arm (`Prose SDD` — `OpenSpec` / Kiro `spec.md -> design.md -> tasks.md`)** against **Treatment Arm (`jezz` `PCE` — 5-phase contract-first EFSM + `JBC` gates)** on identical tasks and held-out adversarial property/fuzz oracles (`Hypothesis`, SplitMix64, `testing/quick`):

| Budget Tier | Languages / Cases | Builds (`SDD` + `PCE`) | Est. Gross Tokens | Est. API Cost (Sonnet-Class) | CLI Invocation |
| :--- | :--- | :---: | ---: | ---: | :--- |
| **`smoke`** (`1` lang) | Go (`2` cases) | `4` | `~0.9M` | `~$1.10` (`$0` via `antigravity:*`) | `uv run jezz benchmark /tmp/jezz-bench --language go --model anthropic:claude-sonnet-4-5` |
| **`core`** (`3` polyglot) | TypeScript + Rust + Go (`6` cases) | `12` | `~1.8M` | `~$3.40` (`$0` via `antigravity:*`) | `uv run jezz benchmark /tmp/jezz-bench --language typescript --model antigravity:claude-sonnet-5-5-medium` (repeat for `rust`, `go`) |
| **`full`** (`4` langs) | Python + TS + Rust + Go (`12` cases) | `24` | `~5.2M` | `~$9.80` | `uv run jezz benchmark /tmp/jezz-bench --language all --model google:gemini-3.8-flash` |

---

## Containerized One-Command Reproduction (`Docker` / `Podman`)

[`Containerfile`](Containerfile) packages Python 3.14, Node 22, Rust stable, Go 1.23, and locked `uv` / `npm` dependencies:

```bash
docker build -f benchmarks/Containerfile -t jezz-repro:0.6.1 .
docker run --rm jezz-repro:0.6.1
```
