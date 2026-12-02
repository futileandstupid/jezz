# `jezz` — Licensure-Grade Software Building Codes, Symbolic Contract Proofs, & Coding-Agent Runtime

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![JBC Edition](https://img.shields.io/badge/JBC-Edition%201.3%20(32%20Codes)-0ea5e9.svg)](docs/jbc-codebook-reference.md)
[![Languages](https://img.shields.io/badge/Languages-Python%20%7C%20TypeScript%20%7C%20Rust%20%7C%20Go-10b981.svg)](docs/getting-started.md)

`jezz` (`v0.7.0`) replaces unverified prose "Spec-Driven Development" (`spec.md` / `- [x]` checklists) with **Permit-and-Contract Engineering (`PCE`)**: **32 machine-checkable Software Building Codes (`JBC` Edition 1.3)**, **bounded AST/CST $\to$ Z3 deductive contract proofs**, **switchable Sheet `A-1`/`E-1` architectural CAD + Layout-vs-Schematic (`LVS`) gates**, and a **Kildall-verified $F_8 = 21$ coding-agent runtime** across **Python, TypeScript, Rust, and Go**.

**Start Here:** [**Getting Started (`5 min`)**](docs/getting-started.md) · [**JBC v1.3 Codebook (`32` Rules)**](docs/jbc-codebook-reference.md) · [**Landscape Comparison**](docs/landscape-comparison.md) · [**Reproducibility (`$0` Audits)**](benchmarks/README.md) · [**Examples Gallery**](examples/README.md) · [**Technical White Paper**](docs/whitepaper.md)

---

## 60-Second Quickstart

```bash
# 1. Inspect any Python, TypeScript, Rust, or Go repo (30 static rules; add --final for all 32)
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.0 jezz inspect .

# 2. Verify @icontract / Pydantic / Zod / Rust / Go contract non-vacuity & Z3 proofs (--require-deductive on pure modules)
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.0 jezz prove .

# 3. Extract interactive Sheet A-1 (Floor Plan) <-> Sheet E-1 (Wiring Schematic) CAD HTML
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.0 jezz blueprint . --write-html blueprint.html

# 4. Scaffold a turnkey CI-verified 2-room project (python | typescript | rust | go)
uvx --from git+https://github.com/futileandstupid/jezz@v0.7.0 jezz init my-service --scaffold rust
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
  uses: futileandstupid/jezz@v0.7.0
  with:
    mode: ${{ github.event_name == 'pull_request' && 'both' || 'full' }}
    blueprint-target: "blueprint.json"
    prove: "require-deductive"
```

---

## Headline Empirical Results ([Reproduce Independently](benchmarks/README.md))

Across **`137` controlled A/B workspace builds** (`Tracks 4, 7, 10, & 21`, including **`48` `Wave 21B` builds across all `4` languages under full prompt/mandate invariant parity**) and **`7.71M` LOC of brownfield OSS audits** (`Tracks 2, 8, & 11`):

| Metric (`Wave 21B` Invariant-Parity 4-Language A/B: `Python` + `TS` + `Rust` + `Go`, `N = 48`) | Control: Prose SDD (`spec.md` / `[x]`) | Treatment: `jezz` `PCE` (`JBC` + Contracts) |
| :--- | :---: | :---: |
| **Methodology-Neutral: Static Typecheck / Compiler** | `17 / 24` (`70.8%` overall · **`5 / 12` = `41.7%` `mypy --strict` on Python**) | `23 / 24` (`95.8%` overall) · **`23 / 23` certified (`100.0%`) & `12 / 12` on `claude_tiered`** |
| **Methodology-Neutral: Arm's Own Self-Test Suite** | `22 / 24` (`91.7%`, `2` broken test suites shipped) | **`23 / 23` certified (`100.0%`)** (`12 / 12` on `claude_tiered`) |
| **Methodology-Neutral: Held-Out Property / Fuzz Oracle** | `24 / 24` (`100.0%`) | `23 / 24` (`95.8%` overall) · **`12 / 12` (`100.0%`) on `claude_tiered` & `12 / 12` on Python** (`1` fail-closed `REVERT` on `claude_sonnet` Go leaving `0` uncertified lines) |
| **Methodology-Neutral: Human-Reviewed Spec Volume** | `550.7` lines/case (`13,217` total) | **`40.5` lines/case (`13.6x` smaller overall · `17.0x` on `claude_tiered`)** |
| **Methodology-Neutral: Output Tokens & Tiered Billed In** | `900,836` out (`583,226` tiered) | **`530,224` out (`-41.1%` overall) · `246,728` out (`-57.7%` tiered) · `-9.3%` tiered billed in (`60.4%` cache hit)** |
| **Methodology-Neutral: Mean Wall-Clock Latency** | `197.06s` overall (`263.90s` tiered) | **`99.33s` (`-49.6%` overall) · `100.98s` (`-61.7%` on `claude_tiered`)** |
| **Statutory `JBC` v1.3 Occupancy (`0` Unwaived Violations)** | `4 / 24` (`16.7%` · `0 / 12` Python, `206` viol. / `14` `LIFE_SAFETY`) | `23 / 24` (`95.8%` overall) · **`12 / 12` (`100.0%`) on `claude_tiered` & `12 / 12` on Python (`0` violations)** |

Verify every published ratio against the committed machine-emitted `ProviderMatrixComparison` JSON outputs ([`benchmarks/results/`](benchmarks/results/)) in `< 2s` via `uv run python benchmarks/verify_published_claims.py`.

> **Methodological Scope & Post-`v0.6.1` Audit Remediation (`Wave 21A -> Wave 21B`):** Post-`v0.6.1` third-party review identified that in archived `Wave 21A`, `3` polyglot tasks (`case_rs_01`, `case_rs_02`, `case_go_01`) omitted tie-break/idempotency rules from `task.prompt` that were present in `task.mandate.invariants`. After enforcing full prompt/mandate behavioral parity across all `12` tasks ([`tasks.py`](src/jezz/evals/tasks.py), [`polyglot_tasks.py`](src/jezz/evals/polyglot_tasks.py)), we executed **`Wave 21B` across all four languages** (`48` fresh live builds = `24` Python + `8` TypeScript + `8` Rust + `8` Go across `claude_sonnet` and `claude_tiered`, committed verbatim in [`benchmarks/results/wave_21b_{python,typescript,rust,go}.json`](benchmarks/results/)): Control SDD passed held-out oracles (`24/24`) once given explicit edge rules, yet failed `mypy --strict` on **`7/12` (`58.3%`)** of Python builds and shipped `2/24` broken self-test suites (`206` `JBC` v1.3 violations, `14` `LIFE_SAFETY`). Under identical invariant inputs, `jezz` `PCE` certified **`12/12` (`100%`) Python builds** and **`12/12` (`100%`) `claude_tiered` builds across all 4 languages** (`23/24` overall; `1` uniform `claude_sonnet` Go run failed closed via `BHV-20 REVERT` leaving `0` uncertified lines) while cutting output tokens by `-41.1%` (`-57.7%` tiered), tiered billed input by `-9.3%`, latency by `-49.6%` (`-61.7%` tiered), and human-reviewed specs by `13.6x–17.0x`. See [`docs/track-21-polyglot-live-benchmark.md`](docs/track-21-polyglot-live-benchmark.md).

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
- **Empirical Field Trials & Benchmarks:** [White Paper](docs/whitepaper.md) · [Reproducibility Suite](benchmarks/README.md) · [Track 2 (`7.41M` Python LOC)](docs/track-2-brownfield-field-trial.md) · [Track 4 (Python A/B Waves 4A–4E)](docs/track-4-sdd-vs-pce-benchmark.md) · [Track 5 (Longitudinal Crucible)](docs/track-5-multi-mandate-crucible.md) · [Track 7 (Prompt Caching)](docs/track-7-prompt-caching-and-providers.md) · [Track 8 (`300K` Polyglot LOC)](docs/track-8-polyglot-inspector.md) · [Track 10 (Claude & GPT-OSS)](docs/track-10-cross-provider-benchmark.md) · [Track 11 (OSS `--ratchet` Renovations)](docs/track-11-brownfield-renovation-crucible.md) · [Track 21 (24-Build Polyglot A/B)](docs/track-21-polyglot-live-benchmark.md) · [Full Roadmap (Tracks 1–26)](docs/empirical-testing-roadmap.md)

## Development & Self-Hosted Verification Gates

```bash
uv run pytest --cov=jezz --cov-fail-under=92
uv run jezz inspect . --final --gate-timeout 300
uv run jezz prove .
uv run jezz prove . --symbol clamp_solver_timeout_ms --require-deductive
uv run mypy .
uv run ruff check . && uv run ruff format --check .
npm --prefix packages/jezz-blueprint run typecheck && npm --prefix packages/jezz-blueprint test
```

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
