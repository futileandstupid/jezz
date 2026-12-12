# `jezz` — Licensure-Grade Software Building Codes, Symbolic Contract Proofs, & Coding-Agent Runtime

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![JBC Edition](https://img.shields.io/badge/JBC-Edition%201.3%20(32%20Codes)-0ea5e9.svg)](docs/jbc-codebook-reference.md)
[![Languages](https://img.shields.io/badge/Languages-Python%20%7C%20TypeScript%20%7C%20Rust%20%7C%20Go-10b981.svg)](docs/getting-started.md)

`jezz` (`v0.9.2`) replaces unverified prose "Spec-Driven Development" (`spec.md` / `- [x]` checklists) with **Permit-and-Contract Engineering (`PCE`)**: **32 machine-checkable Software Building Codes (`JBC` Edition 1.3)**, **bounded AST/CST $\to$ Z3 deductive contract proofs**, **switchable Sheet `A-1`/`E-1` architectural CAD + Layout-vs-Schematic (`LVS`) gates**, and a **Kildall-verified $F_8 = 21$ coding-agent runtime** across **Python, TypeScript, Rust, and Go**.

**Start Here:** [**Getting Started (`5 min`)**](docs/getting-started.md) · [**JBC v1.3 Codebook (`32` Rules)**](docs/jbc-codebook-reference.md) · [**Landscape Comparison**](docs/landscape-comparison.md) · [**Reproducibility (`$0` Audits)**](benchmarks/README.md) · [**Examples Gallery**](examples/README.md) · [**Technical White Paper**](docs/whitepaper.md)

---

## 60-Second Quickstart

```bash
# 1. Inspect any Python, TypeScript, Rust, or Go repo (30 static rules; add --final for all 32)
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz inspect .

# 2. Verify @icontract / Pydantic / Zod / Rust / Go contract non-vacuity & Z3 proofs (--require-deductive on pure modules)
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz prove .

# 3. Extract interactive Sheet A-1 (Floor Plan) <-> Sheet E-1 (Wiring Schematic) CAD HTML
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz blueprint . --write-html blueprint.html

# 4. Scaffold a turnkey CI-verified 2-room project (python | typescript | rust | go)
uvx --from git+https://github.com/futileandstupid/jezz@v0.9.2 jezz init my-service --scaffold rust
```

> **Release Artifacts & SLSA Attestations:** Tagged GitHub Releases publish SLSA-attested Python wheels (`jezz-<ver>-py3-none-any.whl`), sdists, and standalone `@jezz/blueprint` TypeScript CAD tarballs (`jezz-blueprint-<ver>.tgz`) verifiable via `gh attestation verify <artifact> --repo futileandstupid/jezz` (see [Getting Started](docs/getting-started.md#slsa-attested-release-wheels--jezzblueprint-typescript-tarballs)).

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
  uses: futileandstupid/jezz@v0.9.2
  with:
    mode: ${{ github.event_name == 'pull_request' && 'both' || 'full' }}
    blueprint-target: "blueprint.json"
    prove: "require-deductive"
```

---

## Headline Empirical Results ([Reproduce Independently](benchmarks/README.md))

Across **`569` controlled A/B workspace builds** (`Tracks 4, 10, & 21`, plus **`20` 5-archetype matrix & weighted-rubric A/B builds in `Wave 35A`** [`Track 35`](docs/track-35-matrix-live-benchmark.md) and `10` `Track 7` cache-ablation builds; including **`432` stochastic multi-trial Gemini 4 builds across `Wave 21C` (optional SDD verify), `Wave 21D` (`--sdd-require-verify` validator), and `Wave 21E` (explicit mandatory Stage 4 prompt + `--sdd-require-verify`)** with seeded held-out property oracles (`--seed 20261202`) and `432` committed workspaces/SHA-256 transcripts plus **`48` archived single-trial `Wave 21B` Claude 5.5 builds**) and **`8.27M` LOC of 40-SHA-pinned brownfield OSS audits** (`896.7K` LOC across `11` repos in `--tier full` + `7.37M` LOC in `kirodotdev/KiroCrew` in `--tier monorepo`):

| Metric (`3` Trials $\times$ `12` Cases $\times$ `2` Gemini 4 Suites per Wave; `N = 432` Across `Waves 21C, 21D, & 21E`) | Control `SDD`: Optional Verify (`Wave 21C`, `N=72`) | Control `SDD`: Validator Retry (`Wave 21D`, `N=72`) | Control `SDD`: Mandatory Prompt + Verify (`Wave 21E`, `N=72`) | Treatment `jezz` `PCE` (`21C` `N=72` · **`21D` `N=72`** · **`21E` `N=72`**) |
| :--- | :---: | :---: | :---: | :---: |
| **Clean Run Completion (`tool_calls > 0` on `SDD`)** | `72 / 72` (`31 / 72` = `43.1%` verified) | `61 / 72` (`84.7%`; `62 / 72` = `86.1%` verified, `11` retry exh.) | `48 / 72` (`66.7%`; `48 / 72` = `66.7%` verified, `24` retry exh.) | `71 / 72` (`98.6%`) · **`72 / 72` (`100%`)** · **`72 / 72` (`100%`)** |
| **Methodology-Neutral: `src/`-Only Static Typecheck** | **`72 / 72` (`100.0%`)** | `62 / 72` (`86.1%` · `33 / 36` Python) | `48 / 72` (`66.7%` · `28 / 36` Python) | `71 / 72` (`98.6%`) · **`72 / 72` (`100%`)** · **`72 / 72` (`100%`)** |
| **Methodology-Neutral: Full `src/ + tests/` Typecheck** | `65 / 72` (`90.3%` · `29 / 36` Py) | `55 / 72` (`76.4%` · `26 / 36` Py) | `46 / 72` (`63.9%` · `26 / 36` Py) | `71 / 72` (`98.6%`) · **`72 / 72` (`100%`)** · **`72 / 72` (`100%`)** |
| **Methodology-Neutral: Arm's Own Self-Test Suite** | `71 / 72` (`98.6%`) | `61 / 72` (`84.7%`) | `48 / 72` (`66.7%`) | `71 / 71` cert. · **`72 / 72` (`100%`)** · **`72 / 72` (`100%`)** |
| **Methodology-Neutral: Held-Out Property / Fuzz Oracle** | `71 / 72` (`98.6%`) | `62 / 72` (`86.1%` · `33 / 36` Py) | `48 / 72` (`66.7%` · `28 / 36` Py) | `70 / 72` (`97.2%`) · **`72 / 72` (`100%`)** · **`72 / 72` (`100%`)** |
| **Methodology-Neutral: Human-Reviewed Spec Volume** | `356.7` lines/run (`25,685`) | `357.1` lines/run (`25,712`) | `363.0` lines/run (`26,136`) | **`40.5` lines/run (`8.8x` vs `21C`/`21D` · `9.0x` vs `21E`)** |
| **Methodology-Neutral: Gross & Effective Billed Input** | `9.26M` / `8.33M` (`11.1%` hit) | `21.81M` / `20.89M` (`4.7%` hit) | `21.83M` / `20.52M` (`6.7%` hit) | `14.67M`/`12.67M` (`+52.0%` vs `21C`) · **`14.47M`/`12.88M` (`-38.3%` vs `21D`)** · **`14.34M`/`12.45M` (`-39.3%` vs `21E`, `-49.9%` `tiered`, `-38.1%` non-Py)** |
| **Methodology-Neutral: Output Tokens & Mean Latency** | `2.28M` · `136.08s` | `4.56M` · `169.95s` | `4.59M` · `172.44s` | `1.98M`/`95.59s` · **`1.91M` (`-58.1%`)/`94.03s` (`-44.7%`)** · **`1.93M` (`-58.0%`)/`93.98s` (`-45.5%`)** |
| **Statutory `JBC` v1.3 Occupancy (`0` Unwaived Violations)** | `18 / 72` (`25.0%` · `470` viol. / `16` `LS`) | `18 / 72` (`25.0%` · `469` viol. / `40` `LS`) | `12 / 72` (`16.7%` · `413` viol. / `34` `LS`) | `71 / 72` (`98.6%`) · **`72 / 72` (`100%`, `0` viol.)** · **`72 / 72` (`100%`, `0` viol.)** |

Verify all `304` published claims (including favorable/unfavorable cost deltas across Python and non-Python slices, split `src/` vs. `src/ + tests/` typecheck rates, and SDD tool-invocation attribution across `Waves 21B, 21C, 21D, & 21E`) and all `432` `Wave 21C` + `Wave 21D` + `Wave 21E` `transcript.json` SHA-256 digests in `< 3s` via `uv run python benchmarks/verify_published_claims.py`.

> **What Pairing `Wave 21C` (Optional Verify), `Wave 21D`, and `Wave 21E` (Explicit Mandatory Prompt + Verify) Shows:**
> - **Full-Arm Cost Inversion vs. Turn-1 Proactive Subset (`Waves 21C, 21D, & 21E`):** In `Wave 21C`, Stage 4 SDD skipped optional `verify_workspace_draft` on `56.9%` (`41/72`) of runs (`+52.0%` overall / `+32.9%` tiered `PCE` billed input delta, with `7` Python `tests/` `mypy --strict` failures on skipped runs). In `Wave 21D` (output-validator `ModelRetry` with optional Stage 4 prompt wording, recomputed to include all `11` retry-exhausted SDD transcripts and reject scaffold-only workspaces) and **`Wave 21E`** (explicit `MANDATORY: You MUST call verify_workspace_draft ...` Stage 4 prompt + live fixed accounting), monolithic `300–400`-line prose prompts still caused Stage 4 SDD to attempt direct `final_result` submission on Turn 1 in `47/72` (`65.3%`, `21D`) and `54/72` (`75.0%`, `21E`) runs (`11/72` and `24/72` retry exhaustions). Pooled across all `72` runs per arm, **`jezz` `PCE` beat `SDD` on every cost and speed axis in `Wave 21E` (`-34.3%` gross input, `-39.3%` overall / `-49.9%` tiered / `-28.3%` uniform / `-38.1%` non-Python billed input, `-58.0%` output tokens, `-45.5%` latency, winning all `8/8` language $\times$ suite cells; `-38.3%` overall / `-23.2%` non-Python billed input in `21D`, where TypeScript had `+2.5%` / `+21.0%` `PCE` billed input)**. Conversely, on the `25/72` (`21D`) and `18/72` (`21E`) subsets where SDD obeyed the verify rule proactively on Turn 1 without hitting `ModelRetry`, SDD averaged `118.0K` (`21D`) and `117.4K` (`21E`) billed input tokens vs. `176.5K` and `164.9K` on the paired `PCE` runs.
> - **Orthogonal Axis Blindness (`16.7%–25.0%` SDD Occupancy Across All Three Regimes):** Across `432` multi-trial Gemini 4 builds (`21C`, `21D`, `21E`), Control `SDD` achieved `18/72` (`25.0%`), `18/72` (`25.0%`), and `12/72` (`16.7%`; `0 / 108` across all Python runs) `JBC` v1.3 occupancy (`470`, `469`, and `413` violations) vs. **`71/72` (`98.6%`), `72/72` (`100.0%`), and `72/72` (`100.0%`) for `PCE`**—because compiler and functional test tools cannot see structural, security, or fault-containment axes nobody wrote assertions for (`docs/ethos.md`).
> - **Archived `Wave 21B` (`N = 48`, Claude 5.5 — `1` trial/cell, open-loop Stage 4 SDD, summary JSONs without persisted transcripts):** Under 100% prompt/mandate parity, open-loop SDD passed `24/24` oracles at `16.7%` (`4/24`, `206` violations) `JBC` occupancy vs. `23/24` (`95.8%`, `12/12` Python & `claude_tiered`) for `PCE` (`+29.5%` pooled, `+100.9%` uniform `claude_sonnet`, `-9.3%` `claude_tiered` billed input at `60.4%` explicit cache hit). See [`docs/track-21-polyglot-live-benchmark.md`](docs/track-21-polyglot-live-benchmark.md).

---

## Architecture — The Four Pillars

| Pillar | Modules | Specification & Guarantees |
| :--- | :--- | :--- |
| **1. Agent Behavior Basis** | `jezz.behaviors` | [**Pillar 1 Spec**](docs/pillar-1-behavior-basis.md) — Exhaustive $F_8 = 21$ atomic behavior basis (`BHV-01`..`BHV-21`), adjacency legality, and Kildall monotone dataflow fixed-point verification. |
| **2. Software Building Codes, SMT, & Blueprint `LVS`** | `jezz.codes`, `jezz.codes.smt`, `@jezz/blueprint` | [**Pillar 2 Spec**](docs/pillar-2-building-codes.md) · [**Codebook Reference**](docs/jbc-codebook-reference.md) — 32 `JBC` v1.3 provisions (`DBC`, `FLT`, `SEC`, `COG`, `OBS`, `VRF`), polyglot Z3 VCGen (`jezz prove`), and switchable `A-1`/`E-1` CAD + `LVS` (`jezz blueprint`). |
| **3. Permit-and-Contract Engineering (`PCE`)** | `jezz.methodology` | [**Pillar 3A SDD Teardown**](docs/pillar-3a-sdd-teardown.md) · [**Pillar 3B PCE Spec**](docs/pillar-3b-pce-methodology.md) — Reality-probed `ProjectCharter` intake (`jezz charter`), `LotLineAssessment` shear gates, and dual-digest SHA-256 + Z3 `CertificateOfOccupancy` seals (`jezz audit`). |
| **4. Pydantic AI Runtime & Statutory MCP Server** | `jezz.agents`, `jezz.mcp_server` | [**Pillar 4 Spec**](docs/pillar-4-pydantic-ai-runtime.md) · [**CLI & MCP Reference**](docs/cli-and-mcp-reference.md) · [**Testing Matrix & Rubric**](docs/agent-testing-matrix.md) — Typed `pydantic-graph` EFSM across `.py`/`.ts`/`.rs`/`.go`, `PreToolUse` `RED->GREEN` permit gates, custom `.jezz/codes/*.toml` onboarding, 3-tier self-healing telemetry, and 21-tool hot-reloading `stdio` MCP server. |

---

## Documentation & Empirical Reports

- **Guides & Reference:** [Getting Started](docs/getting-started.md) · [CLI, MCP, `jezz.toml`, & Action Reference](docs/cli-and-mcp-reference.md) · [JBC v1.3 Codebook Manual](docs/jbc-codebook-reference.md) · [Ecosystem Landscape Comparison](docs/landscape-comparison.md) · [Interactive CAD Blueprint](docs/interactive-blueprint.md) · [Primary-Source Bibliography](docs/references.md)
- **Empirical Field Trials & Benchmarks:** [White Paper](docs/whitepaper.md) · [Reproducibility Suite](benchmarks/README.md) · [Track 2 (`7.97M` Python LOC / `12`-Repo Lockfile)](docs/track-2-brownfield-field-trial.md) · [Track 4 (Python A/B Waves 4A–4E)](docs/track-4-sdd-vs-pce-benchmark.md) · [Track 5 (Longitudinal Crucible)](docs/track-5-multi-mandate-crucible.md) · [Track 7 (Prompt Caching)](docs/track-7-prompt-caching-and-providers.md) · [Track 8 (`301K` Polyglot LOC)](docs/track-8-polyglot-inspector.md) · [Track 10 (Claude & GPT-OSS)](docs/track-10-cross-provider-benchmark.md) · [Track 11 (OSS `--ratchet` Renovations)](docs/track-11-brownfield-renovation-crucible.md) · [Track 21 (`504`-Build 4-Language A/B)](docs/track-21-polyglot-live-benchmark.md) · [Track 35 (`20`-Build 5-Archetype Matrix & Rubric)](docs/track-35-matrix-live-benchmark.md) · [Full Roadmap (Tracks 1–35)](docs/empirical-testing-roadmap.md)

## Development & Self-Hosted Verification Gates

```bash
uv run pytest --cov=jezz --cov-fail-under=92
uv run jezz inspect . --final --gate-timeout 600
uv run jezz prove .
uv run jezz prove templates/python --require-deductive
uv run jezz prove . --symbol clamp_solver_timeout_ms --symbol compute_weighted_certified_score --require-deductive
uv run mypy .
uv run ruff check . && uv run ruff format --check .
npm --prefix packages/jezz-blueprint run typecheck && npm --prefix packages/jezz-blueprint test
```

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
