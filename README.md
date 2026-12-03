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

Across **`281` controlled A/B workspace builds** (`Tracks 4, 7, 10, & 21`, including **`144` multi-trial `Wave 21C` Gemini 4 builds** with tool-enabled SDD Control, deterministic seeds, and `144` committed workspaces/SHA-256 transcripts plus **`48` `Wave 21B` Claude 5.5 builds**) and **`8.27M` LOC of 40-SHA-pinned brownfield OSS audits** (`896.7K` LOC across `11` repos in `--tier full` + `7.37M` LOC in `kirodotdev/KiroCrew` in `--tier monorepo`):

| Metric (`Wave 21C` Multi-Trial Tool-Parity 4-Language A/B: `3` Trials $\times$ `12` Cases $\times$ `2` Gemini 4 Suites, `N = 144`) | Control: Tool-Enabled Prose SDD (`spec.md` + `verify_workspace_draft`) | Treatment: `jezz` `PCE` (`JBC` v1.3 + Contracts) |
| :--- | :---: | :---: |
| **Methodology-Neutral: Static Typecheck / Compiler** | `65 / 72` (`90.3%` overall · **`29 / 36` = `80.6%` `mypy --strict` on Python**) | `71 / 72` (`98.6%` overall) · **`71 / 71` cert. (`100%`), `36 / 36` Python, & `36 / 36` `gemini_tiered`** |
| **Methodology-Neutral: Arm's Own Self-Test Suite** | `71 / 72` (`98.6%`, `1` broken Python suite on `gemini_tiered`) | **`71 / 71` certified (`100.0%`)** (`36 / 36` Python & `36 / 36` `gemini_tiered`) |
| **Methodology-Neutral: Held-Out Property / Fuzz Oracle** | `71 / 72` (`98.6%`, `1` Go failure on `gemini_hydrogen`) | `70 / 72` (`97.2%` overall) · **`36 / 36` (`100.0% ± 0.0%`) on `gemini_tiered` & `36 / 36` on Python** |
| **Methodology-Neutral: Human-Reviewed Spec Volume** | `356.7` lines/run (`25,685` total) | **`40.5` lines/run (`8.8x` smaller overall · `10.0x` on `gemini_tiered`)** |
| **Methodology-Neutral: Gross & Effective Billed Input** | `9,255,306` gross / `8,332,541` billed (`11.1%` cache hit) | `14,673,895` gross (`+58.5%`) / `12,669,470` billed (**`+52.0%` overall · `+68.2%` `hydrogen` · `+32.9%` `tiered`**, `15.2%`/`29.3%` hit) |
| **Methodology-Neutral: Output Tokens & Mean Latency** | `2,284,810` out · `136.08s` (`176.06s` `tiered`) | **`1,983,480` out (`-13.2%` overall, `-19.2%` `tiered`) · `95.59s` (`-29.8%` overall, `-36.6%` `tiered` — faster in `8/8` cells)** |
| **Statutory `JBC` v1.3 Occupancy (`0` Unwaived Violations)** | `18 / 72` (`25.0%` · `0 / 36` Python, `470` viol. / `16` `LIFE_SAFETY`) | `71 / 72` (`98.6%` overall) · **`36 / 36` (`100.0% ± 0.0%`) on `gemini_tiered` & `36 / 36` on Python (`0` viol. on cert.)** |

Verify all `146` published claims (including both favorable and unfavorable cost deltas across `Waves 21B & 21C`) and all `144` `Wave 21C` `transcript.json` SHA-256 digests in `< 2s` via `uv run python benchmarks/verify_published_claims.py`.

> **Methodological Scope, Multi-Trial Replication, & Complete Cost Disclosure (`Waves 21A -> 21B -> 21C`):**
> - **`Wave 21B` (`N = 48`, Claude 5.5, [`benchmarks/results/wave_21b_*.json`](benchmarks/results/)):** Enforcing 100% prompt/mandate behavioral parity raised open-loop SDD held-out oracle pass to `24/24` (`100%`), while SDD failed `mypy --strict` on `7/12` (`58.3%`) of Python builds (`70.8%` overall typecheck) and shipped `2/24` broken self-test suites (`206` `JBC` violations). `jezz` `PCE` certified `23/24` (`95.8%`) overall (`12/12` on Python and `12/12` on `claude_tiered`), cut output tokens by `-41.1%` (`-57.7%` tiered) and latency by `-49.6%` (`-61.7%` tiered), and traded higher closed-loop gross input (`+81.0%`) for **`+29.5%` pooled effective billed input (`+100.9%` on uniform `claude_sonnet`, `-9.3%` on `claude_tiered` at `60.4%` cache hit)**.
> - **`Wave 21C` (`N = 144`, Gemini 4, `--trials 3 --seed 20261202`, [`benchmarks/results/wave_21c_*.json`](benchmarks/results/) + [`wave_21c_artifacts/`](benchmarks/results/wave_21c_artifacts/)):** Giving Stage 4 SDD a live `verify_workspace_draft` compiler/typecheck + unit-test tool raised Python SDD `mypy --strict` pass to `80.6%` (`29/36`, still leaving `19.4%` broken strict types vs. `100.0%` = `36/36` for `PCE`), while upgrading SDD's Architect to `gemini-4-neon-medium` (`gemini_tiered`) **tripled SDD `LIFE_SAFETY` violations (`4 -> 12`)**. Under Gemini's lower implicit cache-read rate (`15.2%` overall / `29.3%` tiered), `PCE` incurred `+52.0%` overall (`+68.2%` `hydrogen`, `+32.9%` `tiered`; `-20.9%` on Rust `tiered`) effective billed input while cutting output tokens (`-13.2%` / `-19.2%`), beating SDD latency in all `8/8` cells (`-29.8%` / `-36.6%`), and certifying `36/36` (`100% ± 0%`) across `gemini_tiered` and Python. See [`docs/track-21-polyglot-live-benchmark.md`](docs/track-21-polyglot-live-benchmark.md).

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
- **Empirical Field Trials & Benchmarks:** [White Paper](docs/whitepaper.md) · [Reproducibility Suite](benchmarks/README.md) · [Track 2 (`7.97M` Python LOC / `12`-Repo Lockfile)](docs/track-2-brownfield-field-trial.md) · [Track 4 (Python A/B Waves 4A–4E)](docs/track-4-sdd-vs-pce-benchmark.md) · [Track 5 (Longitudinal Crucible)](docs/track-5-multi-mandate-crucible.md) · [Track 7 (Prompt Caching)](docs/track-7-prompt-caching-and-providers.md) · [Track 8 (`301K` Polyglot LOC)](docs/track-8-polyglot-inspector.md) · [Track 10 (Claude & GPT-OSS)](docs/track-10-cross-provider-benchmark.md) · [Track 11 (OSS `--ratchet` Renovations)](docs/track-11-brownfield-renovation-crucible.md) · [Track 21 (`216`-Build 4-Language A/B)](docs/track-21-polyglot-live-benchmark.md) · [Full Roadmap (Tracks 1–31)](docs/empirical-testing-roadmap.md)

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
