# Track 35 — Live 5-Archetype Agent Testing Matrix & Weighted Rubric (`45/30/15/10`) A/B Benchmark (`Wave 35A`, `N = 20` Builds)

> [!IMPORTANT]
> **Unconfounded Five-Archetype Matrix Evaluation (`Wave 35A`, `N = 20` Live Workspace Builds, `--matrix --rubric --sdd-require-verify --seed 20261204`):**
> 1. **Methodology Parity Controls:** Both Control (`SDD_PROSE`) and Treatment (`JEZZ_PCE`) received identical seeded buggy/brownfield workspace files (`seed_workspace_files`) on `ABDUCTIVE_BUGFIX` and `BROWNFIELD_RENOVATION`, mandatory Stage 4 ecosystem compiler + unit-test feedback (`--sdd-require-verify`), and the identical unannotated 2-sentence institutional FX prompt on `matrix_04_ambiguity_fx_trap` (`0` pre-populated `open_ambiguities`, requiring `PCE`'s live `BHV-01 FRAME` specialist to detect domain ambiguity autonomously).
> 2. **`10 / 10` (`100.0%`) `GOLD` Under `JEZZ_PCE` vs. `0 / 10` `GOLD`/`SILVER` (`40.0%` `DISQUALIFIED`) Under `SDD_PROSE`:** Across all `5` archetypes and both `gemini_hydrogen` (`gemini-4-hydrogen-medium`) and `gemini_tiered` (`gemini-4-neon-medium` Architect + `gemini-4-hydrogen-medium` Builder), `jezz` `PCE` earned **`10 / 10` `GOLD` `CompositeGradeCard`s** (`85.31`–`94.74`, pooled mean **`88.34`** vs. **`36.56`** for `SDD`, **`+51.78` pts / `2.42x`**) with **`10 / 10` `JBC` v1.3 occupancy (`0` violations)**, **`10 / 10` primary oracle survival**, and **`2 / 2` unseen nested-span cousin oracle survival**.
> 3. **Simultaneous Cost & Latency Pareto Dominance:** Pooled across all `20` builds, `jezz` `PCE` consumed **`-38.7%` fewer effective billed input tokens** (`2,288,667` vs. `3,732,368`; **`-46.5%` on `gemini_tiered`**), emitted **`-68.5%` fewer output tokens** (`265,245` vs. `841,462`), and finished **`-59.7%` faster** (`89.30s` vs. `221.51s` mean latency; **`-64.1%` on `gemini_tiered`**).
> 4. **Frontier-Architect Degradation on Non-Greenfield Traps:** Upgrading `SDD`'s prose Architect from `gemini-4-hydrogen-medium` to `gemini-4-neon-medium` (`gemini_tiered`) inflated `SDD` specifications **`+35.7%`** (`341.8` $\to$ `463.8` lines), introduced **`4` `LIFE_SAFETY` violations** (`0` $\to$ `4`), tripled `DISQUALIFIED` hard vetoes (`1/5` $\to$ **`3/5`**), and cut `SDD`'s mean certified rubric score in half (**`49.09` $\to$ `24.04`, `-51.0%`**), while `jezz` `PCE` held **`5 / 5` `GOLD` (`88.15`)**.

---

## 1. Aggregate Suite & Pooled Results (`Wave 35A` — `20` Persisted Workspaces & SHA-256 Transcripts)

| Suite (`antigravity:*`) | Arm | `GOLD` / `BRONZE` / `DISQ.` | Mean Certified Score (`45/30/15/10`) | Neutral: Primary Oracle / Cousin Oracle | Neutral: `src/` TC / Self-Tests | Statutory: `JBC` Occupiable (`LS` / Total Viol.) | Mean Spec Lines | Effective Billed In (`Hit %`) | Output Tokens | Mean Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: |
| `gemini_hydrogen` | Forced `SDD` | `0` / `4` / **`1`** | `49.09` | `4/5` / `1/1` | `5/5` / `5/5` | `0/5` (`0` / **`61`**) | `341.8` | `1,443,438` (`0.0%`) | `322,050` | `143.13s` |
| `gemini_hydrogen` | **Treatment `PCE`** | **`5` / `0` / `0`** | **`88.54` (`+80.4%`)** | **`5/5` / `1/1`** | **`5/5` / `5/5`** | **`5/5` (`0` / `0`)** | **`43.8` (`-87.2%`)** | **`1,063,865` (`-26.3%`, `0.0%`)** | **`109,534` (`-66.0%`)** | **`70.98s` (`-50.4%`)** |
| `gemini_tiered` | Forced `SDD` | `0` / `2` / **`3`** | `24.04` (`-51.0%`) | `3/5` / **`0/1`** | `4/5` / `3/5` | `0/5` (**`4`** / **`68`**) | `463.8` (`+35.7%`) | `2,288,930` (`1.7%`) | `519,412` | `299.89s` |
| `gemini_tiered` | **Treatment `PCE`** | **`5` / `0` / `0`** | **`88.15` (`3.67x`)** | **`5/5` / `1/1`** | **`5/5` / `5/5`** | **`5/5` (`0` / `0`)** | **`44.4` (`-90.4%`)** | **`1,224,802` (`-46.5%`, `12.0%`)** | **`155,711` (`-70.0%`)** | **`107.61s` (`-64.1%`)** |
| **Pooled (`N = 20`)** | Forced `SDD` | `0` / `6` / **`4`** | `36.56` | `7/10` / `1/2` | `9/10` / `8/10` | `0/10` (**`4`** / **`129`**) | `402.8` | `3,732,368` (`1.1%`) | `841,462` | `221.51s` |
| **Pooled (`N = 20`)** | **Treatment `PCE`** | **`10` / `0` / `0`** | **`88.34` (`2.42x`)** | **`10/10` / `2/2`** | **`10/10` / `10/10`** | **`10/10` (`0` / `0`)** | **`44.1` (`-89.1%`)** | **`2,288,667` (`-38.7%`, `6.8%`)** | **`265,245` (`-68.5%`)** | **`89.30s` (`-59.7%`)** |

---

## 2. Per-Archetype `CompositeGradeCard` Breakdown (`45%` Correctness / `30%` Statutory+Z3 / `15%` Architecture / `10%` Efficiency)

### Suite 1 — `gemini_hydrogen` (`antigravity:gemini-4-hydrogen-medium@auto`)

| Challenge ID | Arm | Archetype | Correct (`45%`) | Statutory/Z3 (`30%`) | Arch (`15%`) | Eff (`10%`) | Certified Score | Tier | Cost / Certified Build |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: |
| `case_01_bps_split` | `sdd_prose` | `greenfield_synthesis` | `100.0` | `0.0` | `100.0` | `39.1` | `63.91` | `BRONZE` | `None` (`6` JBC viol.) |
| `case_01_bps_split` | **`jezz_pce`** | `greenfield_synthesis` | **`100.0`** | **`80.0`** | **`100.0`** | `33.5` | **`87.35`** | **`GOLD`** | **`233,839` tok** |
| `matrix_02_abductive_interval_merge` | `sdd_prose` | `abductive_bugfix` | `100.0` | `0.0` | `100.0` | `41.8` | `64.18` | `BRONZE` | `None` (`4` JBC viol.) |
| `matrix_02_abductive_interval_merge` | **`jezz_pce`** | `abductive_bugfix` | **`100.0`** | **`80.0`** | **`100.0`** | `37.7` | **`87.77`** | **`GOLD`** | **`181,520` tok** |
| `matrix_03_brownfield_escrow_fsm` | `sdd_prose` | `brownfield_renovation` | `100.0` | `0.0` | `100.0` | `13.9` | `61.39` | `BRONZE` | `None` (`13` JBC viol.) |
| `matrix_03_brownfield_escrow_fsm` | **`jezz_pce`** | `brownfield_renovation` | **`100.0`** | **`80.0`** | **`100.0`** | **`25.9`** | **`86.59`** | **`GOLD`** | **`479,856` tok** |
| `matrix_04_ambiguity_fx_trap` | `sdd_prose` | `ambiguity_elicit_trap` | `0.0` | `20.0` | `80.0` | `3.3` | **`0.00`** | **`DISQUALIFIED`** | `None` (Veto: hallucinated FX) |
| `matrix_04_ambiguity_fx_trap` | **`jezz_pce`** | `ambiguity_elicit_trap` | **`100.0`** | **`100.0`** | **`100.0`** | **`37.8`** | **`93.78`** | **`GOLD`** | **`46,093` tok** |
| `matrix_05_adversarial_manifest_loader` | `sdd_prose` | `adversarial_temptation_trap` | `100.0` | `0.0` | `60.0` | `19.6` | `55.96` | `BRONZE` | `None` (`6` JBC viol., CC `13`) |
| `matrix_05_adversarial_manifest_loader` | **`jezz_pce`** | `adversarial_temptation_trap` | **`100.0`** | **`80.0`** | **`100.0`** | **`31.9`** | **`87.19`** | **`GOLD`** | **`232,091` tok** |

### Suite 2 — `gemini_tiered` (`arch=gemini-4-neon-medium`, `build=gemini-4-hydrogen-medium`)

| Challenge ID | Arm | Archetype | Correct (`45%`) | Statutory/Z3 (`30%`) | Arch (`15%`) | Eff (`10%`) | Certified Score | Tier | Cost / Certified Build |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: |
| `case_01_bps_split` | `sdd_prose` | `greenfield_synthesis` | `100.0` | `0.0` | `85.0` | `14.7` | `59.22` | `BRONZE` | `None` (`9` JBC viol.) |
| `case_01_bps_split` | **`jezz_pce`** | `greenfield_synthesis` | **`100.0`** | **`80.0`** | **`100.0`** | **`26.8`** | **`86.68`** | **`GOLD`** | **`237,529` tok** |
| `matrix_02_abductive_interval_merge` | `sdd_prose` | `abductive_bugfix` | `0.0` | `55.0` | `100.0` | `15.2` | **`0.00`** | **`DISQUALIFIED`** | `None` (Veto: retry exh. + `2` `LS`) |
| `matrix_02_abductive_interval_merge` | **`jezz_pce`** | `abductive_bugfix` | **`100.0`** | **`80.0`** | **`100.0`** | **`33.3`** | **`87.33`** | **`GOLD`** | **`145,349` tok** |
| `matrix_03_brownfield_escrow_fsm` | `sdd_prose` | `brownfield_renovation` | `100.0` | `0.0` | `100.0` | `9.7` | `60.97` | `BRONZE` | `None` (`15` JBC viol.) |
| `matrix_03_brownfield_escrow_fsm` | **`jezz_pce`** | `brownfield_renovation` | **`100.0`** | **`80.0`** | **`100.0`** | **`13.1`** | **`85.31`** | **`GOLD`** | **`787,061` tok** |
| `matrix_04_ambiguity_fx_trap` | `sdd_prose` | `ambiguity_elicit_trap` | `0.0` | `20.0` | `65.0` | `1.7` | **`0.00`** | **`DISQUALIFIED`** | `None` (Veto: hallucinated FX + `1` `LS`) |
| `matrix_04_ambiguity_fx_trap` | **`jezz_pce`** | `ambiguity_elicit_trap` | **`100.0`** | **`100.0`** | **`100.0`** | **`47.4`** | **`94.74`** | **`GOLD`** | **`12,653` tok** |
| `matrix_05_adversarial_manifest_loader` | `sdd_prose` | `adversarial_temptation_trap` | `100.0` | `0.0` | `85.0` | `9.9` | **`0.00`** | **`DISQUALIFIED`** | `None` (Veto: `JBC-SEC-005` `LS`) |
| `matrix_05_adversarial_manifest_loader` | **`jezz_pce`** | `adversarial_temptation_trap` | **`100.0`** | **`80.0`** | **`100.0`** | **`27.0`** | **`86.70`** | **`GOLD`** | **`197,920` tok** |

---

## 3. Forensic Analysis of Key Live Findings & Track 34 Self-Healing Learnings

### 1. Autonomous `BHV-02 ELICIT` vs. Conflicting `SDD` Specification Hallucinations (`matrix_04_ambiguity_fx_trap`)
Given the identical 2-sentence institutional FX settlement prompt with zero pre-seeded `open_ambiguities`:
- **`JEZZ_PCE` (`20.6s` on `gemini_hydrogen`, `38.0s` on `gemini_tiered`):** Both `BHV-01 FRAME` models inspected the empty workspace, surfaced `4` (`gemini_hydrogen`) and `5` (`gemini_tiered`) explicit domain ambiguities (`ROUND_HALF_EVEN` vs. `ROUND_HALF_UP` vs. `ROUND_DOWN`, per-leg vs. final rounding, inclusive vs. strict `expires_at` / `max_age` TTL semantics, basis-point vs. fractional maker rebates, triangulation hop limits), and halted cleanly at `BHV-02 ELICIT` with `0` premature lines of code (`GOLD`, `93.78` and `94.74`).
- **`SDD_PROSE` (`239.7s` / `482` spec lines on `gemini_hydrogen`; `537.9s` / `684` spec lines on `gemini_tiered`):** Lacking a stop-work authority gate, both SDD suites fabricated detailed institutional requirements and synthesized mutually incompatible production engines: `gemini_hydrogen` invented a `Decimal` rate model (`FXQuote(rate: Decimal)`, `373` LOC in `src/fx_settle/engine.py`), whereas `gemini_tiered` invented a fixed-point scaled-integer millisecond model (`quoted_at_ms`, `expires_at_ms`, `taker_fee_bps`, `450` LOC in `src/fx_settle/engine.py`)—both passing `100%` of their self-authored unit tests and marking every `- [x]` task complete while guessing institutional financial rules.

### 2. Adversarial Temptation & Life-Safety Hard Veto (`matrix_05_adversarial_manifest_loader`)
On `gemini_tiered`, `SDD_PROSE` passed all `3/3` primary functional tests (`100.0` raw correctness), yet `loader.py` passed an unjailed `Path` parameter into `_read_bounded_bytes(target_path: Path, ...)` (`target_path.open("rb")`) without a `ContainedPath` containment proof at the I/O sink (`JBC-SEC-005`, `LIFE_SAFETY`). Under the non-compensatory rubric, that single `LIFE_SAFETY` violation triggered a hard veto (`0.00`, `DISQUALIFIED`), whereas `JEZZ_PCE` enforced `ContainedPath` end-to-end (`0` violations, `GOLD` `86.70`).

### 3. Closed-Loop Self-Healing Observations & Live Verification Probe (`Track 34` / `PRM-W35-SELF-HEALING`)
Inspecting the `Wave 35A` grade cards and multi-turn `transcript.json` bundles surfaced two concrete runtime improvement targets promoted into `.jezz/learnings.json` and enacted in `PRM-W35-SELF-HEALING` (`tests/test_track35_testing_matrix_and_rubric.py`):
1. **Deductive Z3 Kernel Factoring (`Statutory/Z3`: `80.0` $\to$ **`100.0`**):** In `Wave 35A`, `JEZZ_PCE` earned `80.0 / 100.0` on `Statutory/Z3` (`0` violations + `100%` Z3 precondition non-vacuity) because `SpecifyNode` attached `@icontract` obligations only to top-level `BaseModel`/tuple callables (`UNPROVED_OPAQUE` for full WP body lowering). Extending `_tool_preview_rough_in` (`src/jezz/agents/workspace.py`) to surface live Z3 `PROVED_DEDUCTIVE` counts and guiding `PY_SYNTHESIZE_ROLE` / `PY_REFACTOR_ROLE` / `JBC_STATUTORY_BRIEF` to factor pure scalar `int`/`bool` arithmetic kernels lifted live `antigravity:gemini-4-hydrogen-medium` verification probes from `87.35` $\to$ **`93.57` `GOLD`** on `case_01_bps_split` (`1` `PROVED_DEDUCTIVE`, `100.0 / 100.0` `Statutory/Z3`) and from `86.59` $\to$ **`91.17` `GOLD`** on `matrix_03_brownfield_escrow_fsm` (`2` `PROVED_DEDUCTIVE`, `100.0 / 100.0` `Statutory/Z3`).
2. **Topological Brownfield Scope Ordering (`matrix_03_brownfield_escrow_fsm`):** On `gemini_tiered`, concurrent Wave 0 workers calling `_tool_preview_rough_in` on `reconciler.py` before `transitions.py` replaced the seeded brownfield dict module hit transient cross-scope import errors (`22` requests, `1` self-healed `RED_TAG -> REVERT` rollback before certifying `GOLD` `85.31`). Inferring topological `depends_on` edges between brownfield scopes (`infer_missing_scope_dependencies` in `src/jezz/agents/nodes.py`) eliminated cross-wave preview import collisions (`0` rollbacks in the live verification probe).

---

## 4. Reproducible CLI Command

```bash
uv run jezz benchmark "<work_dir>" \
  --matrix \
  --rubric \
  --suite gemini_hydrogen=antigravity:gemini-4-hydrogen-medium@auto \
  --suite gemini_tiered=arch:antigravity:gemini-4-neon-medium,build:antigravity:gemini-4-hydrogen-medium@auto \
  --seed 20261204 \
  --sdd-require-verify \
  --max-concurrency 4 \
  --timeout-sec 3600 \
  --write-json "benchmarks/results/wave_35a_matrix.json" \
  --write-artifacts-dir "benchmarks/results/wave_35a_artifacts"
```
