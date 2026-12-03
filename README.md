# `jezz` — Licensure-Grade Software Building Codes, Symbolic Contract Proofs, & Coding-Agent Runtime

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![JBC Edition](https://img.shields.io/badge/JBC-Edition%201.3%20(32%20Codes)-0ea5e9.svg)](docs/jbc-codebook-reference.md)
[![Languages](https://img.shields.io/badge/Languages-Python%20%7C%20TypeScript%20%7C%20Rust%20%7C%20Go-10b981.svg)](docs/getting-started.md)

`jezz` (`v0.7.1`) replaces unverified prose "Spec-Driven Development" (`spec.md` / `- [x]` checklists) with **Permit-and-Contract Engineering (`PCE`)**: **32 machine-checkable Software Building Codes (`JBC` Edition 1.3)**, **bounded AST/CST $\to$ Z3 deductive contract proofs**, **switchable Sheet `A-1`/`E-1` architectural CAD + Layout-vs-Schematic (`LVS`) gates**, and a **Kildall-verified $F_8 = 21$ coding-agent runtime** across **Python, TypeScript, Rust, and Go**.

**Start Here:** [**Getting Started (`5 min`)**](docs/getting-started.md) · [**JBC v1.3 Codebook (`32` Rules)**](docs/jbc-codebook-reference.md) · [**Landscape Comparison**](docs/landscape-comparison.md) · [**Reproducibility (`$0` Audits)**](benchmarks/README.md) · [**Examples Gallery**](examples/README.md) · [**Technical White Paper**](docs/whitepaper.md)

---

## 60-Second Quickstart

```bash
# 1. Inspect any Python, TypeScript, Rust, or Go repo (30 static rules; add --final for all 32)
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.1 jezz inspect .

# 2. Verify @icontract / Pydantic / Zod / Rust / Go contract non-vacuity & Z3 proofs (--require-deductive on pure modules)
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.1 jezz prove .

# 3. Extract interactive Sheet A-1 (Floor Plan) <-> Sheet E-1 (Wiring Schematic) CAD HTML
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.1 jezz blueprint . --write-html blueprint.html

# 4. Scaffold a turnkey CI-verified 2-room project (python | typescript | rust | go)
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.1 jezz init my-service --scaffold rust
```

### 1-Click GitHub Starter Templates & Live PR Showcase

| Ecosystem | Template Repository | Live Showcase |
| :--- | :--- | :--- |
| **Python (`3.14+`)** | [`futileandstupid/jezz-template-python`](https://github.com/futileandstupid/jezz-template-python) | [`futileandstupid/jezz-showcase`](https://github.com/futileandstupid/jezz-showcase) — Live PR #1 blocked on `RED_TAG` + `LVS` `SHORT_CIRCUIT` vs. PR #2 `APPROVED` + `OCCUPANCY_SEALED` |
| **TypeScript (`strict` + `Zod`)** | [`futileandstupid/jezz-template-typescript`](https://github.com/futileandstupid/jezz-template-typescript) | Configured via native [`jezz.toml`](docs/cli-and-mcp-reference.md#3-workspace-configuration-jezztoml--pyprojecttoml) |
| **Rust (`Serde` + `Result`)** | [`futileandstupid/jezz-template-rust`](https://github.com/futileandstupid/jezz-template-rust) | Configured via native [`jezz.toml`](docs/cli-and-mcp-reference.md#3-workspace-configuration-jezztoml--pyprojecttoml) |
| **Go (`1.23+` + `quick.Check`)** | [`futileandstupid/jezz-template-go`](https://github.com/futileandstupid/jezz-template-go) | Configured via native [`jezz.toml`](docs/cli-and-mcp-reference.md#3-workspace-configuration-jezztoml--pyprojecttoml) |

### Reusable GitHub Action (`action.yml`)

```yaml
- name: Enforce JBC v1.3, Blueprint LVS, and Z3 Contract Proof Gate
  uses: futileandstupid/jezz@v0.7.1
  with:
    mode: ${{ github.event_name == 'pull_request' && 'both' || 'full' }}
    blueprint-target: "blueprint.json"
    prove: "require-deductive"
```

---

## Headline Empirical Results ([Reproduce Independently](benchmarks/README.md))

Across **`425` controlled A/B workspace builds** (`Tracks 4, 7, 10, & 21`, including **`288` multi-trial Gemini 4 builds across `Wave 21C` (optional SDD verify) and `Wave 21D` (`--sdd-require-verify`)** with deterministic seeds and `288` committed workspaces/SHA-256 transcripts plus **`48` archived single-trial `Wave 21B` Claude 5.5 builds**) and **`8.27M` LOC of 40-SHA-pinned brownfield OSS audits** (`896.7K` LOC across `11` repos in `--tier full` + `7.37M` LOC in `kirodotdev/KiroCrew` in `--tier monorepo`):

| Metric (`3` Trials $\times$ `12` Cases $\times$ `2` Gemini 4 Suites per Wave; `N = 288` Across `Waves 21C & 21D`) | Control `SDD`: Optional Verify (`Wave 21C`, `N=72`) | Control `SDD`: Forced Verify (`Wave 21D` `--sdd-require-verify`, `N=72`) | Treatment `jezz` `PCE` (`Wave 21C` `N=72` · **`Wave 21D` `N=72`**) |
| :--- | :---: | :---: | :---: |
| **Clean Run Completion (`tool_calls > 0` on `SDD`)** | `72 / 72` (`31 / 72` = `43.1%` verified) | `61 / 72` (`84.7%`; `61 / 61` = `100%` verified, `11` retry exhaust.) | `71 / 72` (`98.6%`) · **`72 / 72` (`100.0% ± 0.0%`)** |
| **Methodology-Neutral: `src/`-Only Static Typecheck** | **`72 / 72` (`100.0%`)** | `65 / 72` (`90.3%`; `61 / 61` clean, `36 / 36` Python `src/`) | `71 / 72` (`98.6%`) · **`72 / 72` (`100.0% ± 0.0%`)** |
| **Methodology-Neutral: Full `src/ + tests/` Typecheck** | `65 / 72` (`90.3%` · `29 / 36` Python) | `58 / 72` (`80.6%` · `29 / 36` Python; `6/32` clean Py failed `tests/`) | `71 / 72` (`98.6%`) · **`72 / 72` (`100.0% ± 0.0%`)** |
| **Methodology-Neutral: Arm's Own Self-Test Suite** | `71 / 72` (`98.6%`) | `61 / 72` (`84.7%`; `60 / 61` = `98.4%` clean) | `71 / 71` cert. · **`72 / 72` (`100.0% ± 0.0%`)** |
| **Methodology-Neutral: Held-Out Property / Fuzz Oracle** | `71 / 72` (`98.6%`) | `62 / 72` (`86.1%` · `33 / 36` Python) | `70 / 72` (`97.2%`, `36/36` tiered) · **`72 / 72` (`100.0% ± 0.0%`)** |
| **Methodology-Neutral: Human-Reviewed Spec Volume** | `356.7` lines/run (`25,685` total) | `300.7` lines/run (`21,651` total) | **`40.5` lines/run (`8.8x` vs `21C` · `7.4x` / `8.5x` tiered vs `21D`)** |
| **Methodology-Neutral: Gross & Effective Billed Input** | `9.26M` gross / `8.33M` billed (`11.1%` hit) | `17.90M` gross / `17.09M` billed (`5.0%` hit) | `14.67M` / `12.67M` (`+52.0%` vs `21C`) · **`14.47M` (`-19.1%`) / `12.88M` (`-24.6%` vs `21D`, `-36.6%` `tiered`)** |
| **Methodology-Neutral: Output Tokens & Mean Latency** | `2.28M` out · `136.08s` (`176.06s` `tiered`) | `3.74M` out · `169.95s` (`198.26s` `tiered`) | `1.98M` (`-13.2%`) / `95.59s` (`-29.8%`) · **`1.91M` (`-49.0%`) / `94.03s` (`-44.7%` vs `21D`, `-50.3%` `tiered`)** |
| **Statutory `JBC` v1.3 Occupancy (`0` Unwaived Violations)** | `18 / 72` (`25.0%` · `0/36` Py, `470` viol. / `16` `LS`) | `18 / 72` (`25.0%` · `0/36` Py, `466` viol. / `40` `LS`) | `71 / 72` (`98.6%`, `36/36` tiered & Py) · **`72 / 72` (`100.0% ± 0.0%`, `0` viol.)** |

Verify all `229` published claims (including favorable/unfavorable cost deltas, split `src/` vs. `src/ + tests/` typecheck rates, and SDD tool-invocation attribution across `Waves 21B, 21C, & 21D`) and all `288` `Wave 21C` + `Wave 21D` `transcript.json` SHA-256 digests in `< 3s` via `uv run python benchmarks/verify_published_claims.py`.

> **What Pairing `Wave 21C` (Optional Verify) with `Wave 21D` (`--sdd-require-verify`) Proves:**
> - **Why Unverified SDD Looked Cheaper on Input Tokens (`Wave 21C` vs. `Wave 21D`):** In `Wave 21C`, Stage 4 SDD skipped optional `verify_workspace_draft` on `56.9%` (`41/72`) of runs (`+52.0%` overall / `+32.9%` tiered `PCE` billed input delta, while SDD shipped `7` Python `tests/` `mypy --strict` failures on skipped runs). When **`Wave 21D` (`--sdd-require-verify`)** required Stage 4 SDD to invoke `verify_workspace_draft`, re-sending `300–400` lines of `spec.md + design.md + tasks.md` plus full patch bundles across tool turns doubled SDD's billed input (`8.33M -> 17.09M`) and caused `11/72` (`15.3%`) monolithic retry exhaustions—inverting Gemini 4 costs in favor of **`jezz` `PCE` across all four axes (`-19.1%` gross input, `-24.6%` overall / `-36.6%` tiered billed input, `-49.0%` output tokens, `-44.7%` / `-50.3%` latency)** while `PCE` certified **`72 / 72` (`100.0% ± 0.0%`)** across all 4 languages and both suites!
> - **Orthogonal Axis Blindness (`25.0%` SDD Occupancy in Both Regimes):** Whether `verify_workspace_draft` was optional (`Wave 21C`, `71/72` oracle) or mandatory (`Wave 21D`, `61/61` tool calls on clean runs), Control `SDD` achieved the **exact same `18 / 72` (`25.0%`; `0 / 72` across Python) `JBC` v1.3 occupancy**, shipping `470` (`21C`) and `466` (`21D`, `40` `LIFE_SAFETY`, `10 -> 22` Python `LIFE_SAFETY` jump on `gemini_tiered`) violations—because compiler and functional test tools cannot see structural, security, or fault-containment axes nobody wrote assertions for (`docs/ethos.md`).
> - **Archived `Wave 21B` (`N = 48`, Claude 5.5 — `1` trial/cell, open-loop Stage 4 SDD, summary JSONs without persisted transcripts; multi-trial `Wave 21E` queued for quota reset):** Under 100% prompt/mandate parity, open-loop SDD passed `24/24` oracles at `16.7%` (`4/24`, `206` violations) `JBC` occupancy vs. `23/24` (`95.8%`, `12/12` Python & `claude_tiered`) for `PCE` (`+29.5%` pooled, `+100.9%` uniform `claude_sonnet`, `-9.3%` `claude_tiered` billed input at `60.4%` explicit cache hit). See [`docs/track-21-polyglot-live-benchmark.md`](docs/track-21-polyglot-live-benchmark.md).

---

## Architecture — The Four Pillars

| Pillar | Modules | Specification & Guarantees |
| :--- | :--- | :--- |
| **1. Agent Behavior Basis** | `jezz.behaviors` | [**Pillar 1 Spec**](docs/pillar-1-behavior-basis.md) — Exhaustive $F_8 = 21$ atomic behavior basis (`BHV-01`..`BHV-21`), adjacency legality, and Kildall monotone dataflow fixed-point verification. |
| **2. Software Building Codes, SMT, & Blueprint `LVS`** | `jezz.codes`, `jezz.codes.smt`, `@jezz/blueprint` | [**Pillar 2 Spec**](docs/pillar-2-building-codes.md) · [**Codebook Reference**](docs/jbc-codebook-reference.md) — 32 `JBC` v1.3 provisions (`DBC`, `FLT`, `SEC`, `COG`, `OBS`, `VRF`), polyglot Z3 VCGen (`jezz prove`), and switchable `A-1`/`E-1` CAD + `LVS` (`jezz blueprint`). |
| **3. Permit-and-Contract Engineering (`PCE`)** | `jezz.methodology` | [**Pillar 3A SDD Teardown**](docs/pillar-3a-sdd-teardown.md) · [**Pillar 3B PCE Spec**](docs/pillar-3b-pce-methodology.md) — Reality-probed `ProjectCharter` intake (`jezz charter`), `LotLineAssessment` shear gates, and dual-digest SHA-256 + Z3 `CertificateOfOccupancy` seals (`jezz audit`). |
| **4. Pydantic AI Runtime & Statutory MCP Server** | `jezz.agents`, `jezz.mcp_server` | [**Pillar 4 Spec**](docs/pillar-4-pydantic-ai-runtime.md) · [**CLI & MCP Reference**](docs/cli-and-mcp-reference.md) — Typed `pydantic-graph` EFSM across `.py`/`.ts`/`.rs`/`.go`, scheme-routed secrets (`env://`, `pass://`, `op://`, `keychain://`), and 14-tool hot-reloading `stdio` MCP server. |

---

## Documentation & Empirical Reports

- **Guides & Reference:** [Getting Started](docs/getting-started.md) · [CLI, MCP, `jezz.toml`, & Action Reference](docs/cli-and-mcp-reference.md) · [JBC v1.3 Codebook Manual](docs/jbc-codebook-reference.md) · [Ecosystem Landscape Comparison](docs/landscape-comparison.md) · [Interactive CAD Blueprint](docs/interactive-blueprint.md) · [Primary-Source Bibliography](docs/references.md)
- **Empirical Field Trials & Benchmarks:** [White Paper](docs/whitepaper.md) · [Reproducibility Suite](benchmarks/README.md) · [Track 2 (`7.97M` Python LOC / `12`-Repo Lockfile)](docs/track-2-brownfield-field-trial.md) · [Track 4 (Python A/B Waves 4A–4E)](docs/track-4-sdd-vs-pce-benchmark.md) · [Track 5 (Longitudinal Crucible)](docs/track-5-multi-mandate-crucible.md) · [Track 7 (Prompt Caching)](docs/track-7-prompt-caching-and-providers.md) · [Track 8 (`301K` Polyglot LOC)](docs/track-8-polyglot-inspector.md) · [Track 10 (Claude & GPT-OSS)](docs/track-10-cross-provider-benchmark.md) · [Track 11 (OSS `--ratchet` Renovations)](docs/track-11-brownfield-renovation-crucible.md) · [Track 21 (`360`-Build 4-Language A/B)](docs/track-21-polyglot-live-benchmark.md) · [Full Roadmap (Tracks 1–31)](docs/empirical-testing-roadmap.md)

## Development & Self-Hosted Verification Gates

```bash
uv run pytest --cov=jezz --cov-fail-under=92
uv run jezz inspect . --final --gate-timeout 300
uv run jezz prove .
uv run jezz prove templates/python --require-deductive
uv run jezz prove . --symbol clamp_solver_timeout_ms --symbol compute_cache_hit_ratio --require-deductive
uv run mypy .
uv run ruff check . && uv run ruff format --check .
npm --prefix packages/jezz-blueprint run typecheck && npm --prefix packages/jezz-blueprint test
```

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
