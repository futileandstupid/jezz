# `jezz` Empirical Reproducibility Guide (`$0` Static Audits & Budgeted Live A/B Suites)

Every empirical table reported in [`docs/whitepaper.md`](../docs/whitepaper.md) and [`README.md`](../README.md) can be reproduced independently across escalating cost and compute tiers.

---

## Level 0 — Offline Telemetry, Transcript Digest, Self-Hosted `JBC` v1.3, & Z3 Proof Reproduction (`$0` / `< 15s`)

Requires zero API keys and zero network calls once dependencies are synced:

```bash
# 1. Verify all 304 published claims (favorable & unfavorable cost deltas, split src/ vs. src/+tests/
#    typecheck rates, and SDD tool-invocation attribution across Waves 21B, 21C, 21D, & 21E)
#    plus all 432 Wave 21C + Wave 21D + Wave 21E workspace & transcript.json SHA-256 digests:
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

# 4. Verify polyglot starter templates, reproducibility suite, 5-archetype matrix, and external audit regressions
uv run pytest tests/test_track28_polyglot_templates.py tests/test_track29_repro_and_examples.py tests/test_track35_testing_matrix_and_rubric.py tests/test_post_v070_audit_findings.py tests/test_third_review_remediation.py tests/test_fourth_review_remediation.py tests/test_fifth_review_remediation.py tests/test_fifth_review_redteam.py
```

### Committed Machine-Emitted `Wave 35A` (`N = 20`), `Wave 21E` (`N = 144`), `Wave 21D` (`N = 144`), `Wave 21C` (`N = 144`), & Archived `Wave 21B` (`N = 48`) Artifacts
- **`Wave 35A` 5-Archetype Agent Testing Matrix & Weighted Rubric (`45/30/15/10`) Live A/B (`20` Builds = `5` Archetypes $\times$ `2` Gemini 4 Suites $\times$ `2` Arms, oracle `--seed 20261204`, `--matrix --rubric --sdd-require-verify`):** [`results/wave_35a_matrix.json`](results/wave_35a_matrix.json), [`results/wave_35a_artifacts/`](results/wave_35a_artifacts/) (`20` SHA-256 `transcript.json` bundles audited in `tests/test_track35_testing_matrix_and_rubric.py`), and [`docs/track-35-matrix-live-benchmark.md`](../docs/track-35-matrix-live-benchmark.md). Treatment `jezz` `PCE` achieved **`10 / 10` (`100.0%`) `GOLD` grade cards** (`mean = 88.34`, `0` violations, `10/10` primary oracle, `2/2` unseen cousin oracle, genuine `2`-turn `BHV-02 ELICIT` halts on `matrix_04_ambiguity_fx_trap` from the raw prompt) while consuming **`-38.7%` fewer effective billed input tokens** (`2,288,667` vs. `3,732,368`), **`-68.5%` fewer output tokens** (`265,245` vs. `841,462`), and **`-59.7%` lower latency** (`89.30s` vs. `221.51s`). Forced-verify `SDD` Control earned **`0 / 10` `GOLD` or `SILVER`** (`6` `BRONZE`, **`4 / 10` `DISQUALIFIED`**, `mean = 36.56`), degrading from `49.09` (`gemini_hydrogen`) to **`24.04` (`-51.0%`, `3/5` `DISQUALIFIED`, `4` `LIFE_SAFETY` defects)** when upgraded to `gemini_tiered`.
- **`Wave 21E` Multi-Trial Explicit-Mandatory-Verification Artifacts (`144` Builds = `3` Trials $\times$ `12` Cases $\times$ `2` Gemini 4 Suites $\times$ `2` Arms, oracle `--seed 20261202`, `--sdd-require-verify`):** [`results/wave_21e_{python,typescript,rust,go}.json`](results/) and [`results/wave_21e_artifacts/{python,typescript,rust,go}/`](results/wave_21e_artifacts/) contain every per-trial `ArmRunOutcome` (including accumulated token/spec telemetry on retry-exhausted runs and scaffold-filtered typecheck verdicts), generated `workspace/` snapshot, and host-scrubbed multi-turn LLM `transcript.json` (`144` bundles verified by SHA-256 in [`verify_published_claims.py`](verify_published_claims.py)). Under explicit `MANDATORY` Stage 4 `verify_workspace_draft` instructions, `jezz` `PCE` beat `SDD` across all four cost/speed axes and all `8 / 8` cells (**`-34.3%` gross input**, **`-39.3%` overall / `-49.9%` tiered / `-28.3%` uniform / `-38.1%` non-Python billed input**, **`-58.0%` output tokens**, **`-45.5%` / `-47.7%` latency**) and certified **`72/72` (`100.0% ± 0.0%`, `0` violations)** vs. `12/72` (`16.7%`, `413` violations / `34` `LIFE_SAFETY`, `48/72` clean completions) for `SDD`. (Even with mandatory prompt wording, SDD attempted direct Turn-1 `final_result` submission on `54/72` = `75.0%` runs; on the `18/72` runs where SDD called `verify_workspace_draft` proactively on Turn 1 without `ModelRetry`, SDD averaged `117.4K` billed input vs. `164.9K` on paired `PCE` runs.)
- **`Wave 21D` Multi-Trial Forced-Verification Artifacts (`144` Builds, oracle `--seed 20261202`, `--sdd-require-verify`, Recomputed Failed-Run & Scaffold Telemetry):** [`results/wave_21d_{python,typescript,rust,go}.json`](results/) and [`results/wave_21d_artifacts/{python,typescript,rust,go}/`](results/wave_21d_artifacts/) (`144` SHA-256 bundles; recomputed offline from transcripts to include `+3,907,130` gross / `+3,794,901` billed input and `+816,991` output tokens across `11` retry-exhausted SDD runs and `3` scaffold-only Python runs marked `False` on typecheck). Full-arm `PCE` outperformed `SDD` across all four axes (**`-33.6%` gross input**, **`-38.3%` overall / `-49.0%` tiered / `-27.1%` uniform / `-23.2%` non-Python billed input**, **`-58.1%` output tokens**, **`-44.7%` / `-50.3%` latency**), certifying **`72/72` (`100.0% ± 0.0%`)** vs. `18/72` (`25.0%`, `469` violations / `40` `LIFE_SAFETY`) for `SDD` (on the `25/72` Turn-1 proactive SDD subset, SDD averaged `118.0K` vs. `176.5K` `PCE` billed input).
- **`Wave 21C` Multi-Trial Optional-Verification Artifacts (`144` Builds, oracle `--seed 20261202`):** [`results/wave_21c_{python,typescript,rust,go}.json`](results/) and [`results/wave_21c_artifacts/{python,typescript,rust,go}/`](results/wave_21c_artifacts/) (`144` SHA-256 bundles). Stage 4 `SDD` Control was equipped with optional `verify_workspace_draft(patches)` (invoked voluntarily on `31/72` = `43.1%` of 4-lang runs and `10/36` = `27.8%` of Python runs). SDD passed `src/`-only typechecking on `72/72` (`100.0%`) and held-out oracles on `71/72` (`98.6%`), incurred `7` Python `tests/` `mypy --strict` errors on skipped runs, and achieved `18/72` (`25.0%`, `470` violations / `16` `LIFE_SAFETY`) `JBC` occupancy vs. `71/72` (`98.6%`) for `PCE` (`+52.0%` overall / `+32.9%` tiered `PCE` billed input when `56.9%` of SDD runs skipped verification).
- **Archived `Wave 21B` Single-Trial Open-Loop Artifacts (`48` Claude 5.5 Builds):** [`results/wave_21b_{python,typescript,rust,go}.json`](results/) contain `48` single-trial summary records across `claude_sonnet` and `claude_tiered` (`1` run/cell, open-loop Stage 4 SDD without `verify_workspace_draft`, no persisted transcripts).
- **Complete Cost & Neutral-vs-Statutory Accounting:** [`verify_published_claims.py`](verify_published_claims.py) audits **all `304` claims** and **`432` SHA-256 transcript bundles** side-by-side (`Wave 21E` explicit mandatory-verify: `-39.3%` overall / `-49.9%` tiered billed input; `Wave 21D` forced-verify: `-38.3%` overall / `-49.0%` tiered billed input; `Wave 21C` optional-verify: `+52.0%` overall / `+32.9%` tiered billed input; `Wave 21B`: `+29.5%` overall / `-9.3%` tiered / `+100.9%` uniform billed input) while reporting methodology-neutral endpoints (`src/` vs. `src/+tests/` typecheck, self-tests, held-out oracles) separately from `JBC` v1.3 occupancy.

---

## Level 1 — External Open-Source Brownfield Corpus Reproduction (`$0` LLM Cost / Git Network Only)

[`brownfield_corpus.lock.json`](brownfield_corpus.lock.json) pins exact Git repository URLs and immutable 40-character commit SHAs for **all `12` external open-source repositories** audited across Tracks 2, 8, and 11 (`20,040` units / **`8,266,391` LOC** / `21,627` `LIFE_SAFETY` findings under `JBC` v1.3, cleanly separating the `11` non-monorepo repositories totaling **`896,661` LOC** in `--tier full` from the `7,369,730`-LOC `kirodotdev/KiroCrew` monorepo in `--tier monorepo`):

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

Live head-to-head trials pit **Control Arm (Tool-Enabled `Prose SDD` — `spec.md -> design.md -> tasks.md -> verify_workspace_draft`)** against **Treatment Arm (`jezz` `PCE` — 5-phase contract-first EFSM + `JBC` gates)** across stochastic LLM trials (`--trials`) graded by seeded held-out property/fuzz oracles (`--seed`):

| Budget Tier | Languages / Cases | Builds (`SDD` + `PCE`) | CLI Invocation |
| :--- | :--- | :---: | :--- |
| **`smoke`** (`1` lang, `1` trial) | Go (`2` cases) | `4` | `uv run jezz benchmark /tmp/jezz-bench --language go --model antigravity:gemini-4-hydrogen-medium --seed 20261202 --write-artifacts-dir /tmp/jezz-bench/artifacts` |
| **`full`** (`4` langs, `1` trial) | Python + TS + Rust + Go (`12` cases) | `24` | `uv run jezz benchmark /tmp/jezz-bench --language all --model antigravity:gemini-4-hydrogen-medium --seed 20261202` |
| **`wave_21e`** (`4` langs, `3` trials $\times$ `2` suites) | All `12` cases $\times$ `3` trials | `144` | See [`docs/track-21-polyglot-live-benchmark.md`](../docs/track-21-polyglot-live-benchmark.md#5-reproducible-multi-trial-4-language-cli-commands) (`--trials 3 --seed 20261202 --sdd-require-verify --write-artifacts-dir`) |
| **`wave_35a`** (`5` archetypes $\times$ `2` suites, `45/30/15/10` rubric) | All `5` matrix archetypes | `20` | See [`docs/track-35-matrix-live-benchmark.md`](../docs/track-35-matrix-live-benchmark.md#4-reproducible-cli-command) (`--matrix --rubric --seed 20261204 --sdd-require-verify --write-artifacts-dir`) |

---

## Containerized One-Command Reproduction (`Docker` / `Podman`)

[`Containerfile`](Containerfile) packages Python 3.14, Node 22 (`typescript` / `tsc`), Rust stable, Go 1.23, and locked `uv` / `npm` dependencies:

```bash
docker build -f benchmarks/Containerfile -t jezz-repro:0.9.0 .
docker run --rm jezz-repro:0.9.0
```
