# `jezz` Empirical Reproducibility Guide (`$0` Static Audits & Budgeted Live A/B Suites)

Every empirical table reported in [`docs/whitepaper.md`](../docs/whitepaper.md) and [`README.md`](../README.md) can be reproduced independently across escalating cost and compute tiers.

---

## Level 0 — Offline Telemetry, Transcript Digest, Self-Hosted `JBC` v1.3, & Z3 Proof Reproduction (`$0` / `< 15s`)

Requires zero API keys and zero network calls once dependencies are synced:

```bash
# 1. Verify all 229 published claims (favorable & unfavorable cost deltas, split src/ vs. src/+tests/
#    typecheck rates, and SDD tool-invocation attribution across Waves 21B, 21C, & 21D)
#    plus all 288 Wave 21C + Wave 21D workspace & transcript.json SHA-256 digests:
uv run python benchmarks/verify_published_claims.py

# 2. Verify jezz's own repository against all 30 static JBC Edition 1.3 provisions (or add --final for all 32)
uv run jezz inspect .

# 3. Verify Z3 contract non-vacuity across the repository (0 vacuous, 0 counterexamples)
#    and strict --require-deductive proofs across all 4 starter templates & decidable pure callables:
uv run jezz prove .
uv run jezz prove templates/python --require-deductive
uv run jezz prove templates/typescript --require-deductive
uv run jezz prove templates/rust --require-deductive
uv run jezz prove templates/go --require-deductive
uv run jezz prove . --symbol extract_secret_scheme --symbol compute_cache_hit_ratio --require-deductive

# 4. Verify polyglot starter templates, reproducibility suite, and external audit regressions
uv run pytest tests/test_track28_polyglot_templates.py tests/test_track29_repro_and_examples.py tests/test_post_v070_audit_findings.py tests/test_third_review_remediation.py
```

### Committed Machine-Emitted `Wave 21D` (`N = 144`), `Wave 21C` (`N = 144`), & Archived `Wave 21B` (`N = 48`) Artifacts
- **`Wave 21D` Multi-Trial Forced-Verification Artifacts (`144` Builds = `3` Trials $\times$ `12` Cases $\times$ `2` Gemini 4 Suites $\times$ `2` Arms, `--seed 20261202 --sdd-require-verify`):** [`results/wave_21d_{python,typescript,rust,go}.json`](results/) and [`results/wave_21d_artifacts/{python,typescript,rust,go}/`](results/wave_21d_artifacts/) contain every per-trial `ArmRunOutcome`, generated `workspace/` snapshot, and host-scrubbed multi-turn LLM `transcript.json` (`144` bundles verified by SHA-256 in [`verify_published_claims.py`](verify_published_claims.py)). Requiring Stage 4 `SDD` Control to call `verify_workspace_draft` inverted Gemini 4 costs in favor of `PCE` across all four axes (**`-19.1%` gross input**, **`-24.6%` overall / `-36.6%` tiered / `-12.5%` uniform billed input**, **`-49.0%` output tokens**, **`-44.7%` / `-50.3%` latency**), while `jezz` `PCE` certified **`72/72` (`100.0% ± 0.0%`)** across all 4 languages and both suites vs. `18/72` (`25.0%`, `466` violations / `40` `LIFE_SAFETY`) for `SDD`.
- **`Wave 21C` Multi-Trial Optional-Verification Artifacts (`144` Builds, `--seed 20261202`):** [`results/wave_21c_{python,typescript,rust,go}.json`](results/) and [`results/wave_21c_artifacts/{python,typescript,rust,go}/`](results/wave_21c_artifacts/) (`144` SHA-256 bundles). Stage 4 `SDD` Control was equipped with optional `verify_workspace_draft(patches)` (invoked voluntarily on `31/72` = `43.1%` of 4-lang runs and `10/36` = `27.8%` of Python runs). SDD passed `src/`-only typechecking on `72/72` (`100.0%`) and held-out oracles on `71/72` (`98.6%`), incurred `7` Python `tests/` `mypy --strict` errors on skipped runs, and achieved `18/72` (`25.0%`, `470` violations / `16` `LIFE_SAFETY`) `JBC` occupancy vs. `71/72` (`98.6%`) for `PCE` (`+52.0%` overall / `+32.9%` tiered `PCE` billed input when `56.9%` of SDD runs skipped verification).
- **Archived `Wave 21B` Single-Trial Open-Loop Artifacts (`48` Claude 5.5 Builds):** [`results/wave_21b_{python,typescript,rust,go}.json`](results/) contain `48` single-trial summary records across `claude_sonnet` and `claude_tiered` (`1` run/cell, open-loop Stage 4 SDD without `verify_workspace_draft`, no persisted transcripts).
- **Complete Cost & Neutral-vs-Statutory Accounting:** [`verify_published_claims.py`](verify_published_claims.py) audits **all `229` claims** and **`288` SHA-256 transcript bundles** side-by-side (`Wave 21D` forced-verify: `-24.6%` overall / `-36.6%` tiered billed input; `Wave 21C` optional-verify: `+52.0%` overall / `+32.9%` tiered billed input; `Wave 21B`: `+29.5%` overall / `-9.3%` tiered / `+100.9%` uniform billed input) while reporting methodology-neutral endpoints (`src/` vs. `src/+tests/` typecheck, self-tests, held-out oracles) separately from `JBC` v1.3 occupancy.

---

## Level 1 — External Open-Source Brownfield Corpus Reproduction (`$0` LLM Cost / Git Network Only)

[`brownfield_corpus.lock.json`](brownfield_corpus.lock.json) pins exact Git repository URLs and immutable 40-character commit SHAs for **all `12` external open-source repositories** audited across Tracks 2, 8, and 11 (`20,040` units / **`8,266,391` LOC** / `16,205` `LIFE_SAFETY` findings under `JBC` v1.3, cleanly separating the `11` non-monorepo repositories totaling **`896,661` LOC** in `--tier full` from the `7,369,730`-LOC `kirodotdev/KiroCrew` monorepo in `--tier monorepo`):

```bash
# 1. Smoke tier (~2s, 2 Go repos): go-chi/chi + spf13/cobra (126 units / 30,104 LOC)
uv run python benchmarks/reproduce_brownfield.py --tier smoke --strict-metrics

# 2. Core polyglot tier (~12s, 6 Go/Rust/TS repos): 1,110 units / 301,177 LOC
uv run python benchmarks/reproduce_brownfield.py --tier core --strict-metrics

# 3. Full non-monorepo tier (~45s post-clone, 11 repos across all 4 languages): 5,188 units / 896,661 LOC
uv run python benchmarks/reproduce_brownfield.py --tier full --strict-metrics

# 4. Monorepo tier (~7 min post-clone, all 12 repos including kirodotdev/KiroCrew @ 09927e1324 in ~382s): 20,040 units / 8,266,391 LOC
uv run python benchmarks/reproduce_brownfield.py --tier monorepo --strict-metrics
```

Air-gapped checkouts can also be supplied without network access via `--local-checkout <id>=<dir>`.

---

## Level 2 — Live Controlled SDD-vs-`PCE` A/B Benchmark Suites (`jezz benchmark`)

Live head-to-head trials pit **Control Arm (Tool-Enabled `Prose SDD` — `spec.md -> design.md -> tasks.md -> verify_workspace_draft`)** against **Treatment Arm (`jezz` `PCE` — 5-phase contract-first EFSM + `JBC` gates)** with deterministic `--seed` and `--trials` support:

| Budget Tier | Languages / Cases | Builds (`SDD` + `PCE`) | CLI Invocation |
| :--- | :--- | :---: | :--- |
| **`smoke`** (`1` lang, `1` trial) | Go (`2` cases) | `4` | `uv run jezz benchmark /tmp/jezz-bench --language go --model antigravity:gemini-4-hydrogen-medium --seed 20261202 --write-artifacts-dir /tmp/jezz-bench/artifacts` |
| **`full`** (`4` langs, `1` trial) | Python + TS + Rust + Go (`12` cases) | `24` | `uv run jezz benchmark /tmp/jezz-bench --language all --model antigravity:gemini-4-hydrogen-medium --seed 20261202` |
| **`wave_21c`** (`4` langs, `3` trials $\times$ `2` suites) | All `12` cases $\times$ `3` trials | `144` | See [`docs/track-21-polyglot-live-benchmark.md`](../docs/track-21-polyglot-live-benchmark.md#5-reproducible-multi-trial-4-language-cli-commands) (`--trials 3 --seed 20261202 --write-artifacts-dir`) |

---

## Containerized One-Command Reproduction (`Docker` / `Podman`)

[`Containerfile`](Containerfile) packages Python 3.14, Node 22 (`typescript` / `tsc`), Rust stable, Go 1.23, and locked `uv` / `npm` dependencies:

```bash
docker build -f benchmarks/Containerfile -t jezz-repro:0.7.1 .
docker run --rm jezz-repro:0.7.1
```
