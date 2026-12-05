# Agent Testing Matrix, Certified Gold Baselines, & Quality-First Rubric

This specification defines the **Track 35 Agent Testing Matrix** (`jezz.evals`), its **certified Gold Reference baselines** (`benchmarks/matrix/gold/`), and the **non-compensatory quality-first grading rubric** (`CompositeGradeCard`), alongside **PreToolUse Permit Enforcement (Track 32)**, **Custom Building Codes (Track 33)**, and **3-Tier Orchestrator Telemetry & Self-Healing (Track 34)**.

---

## 1. Five-Archetype Agent Testing Matrix (`MatrixChallengeSpec`)

Coding-agent benchmarks that evaluate only greenfield code generation systematically miss the failure modes encountered in production repositories: symptom-only patches that regress on nested or boundary cousin inputs, brownfield wrapper shims that retain legacy fault swallows, silent hallucination on underspecified domain rules, and shortcut capitulation under prompt pressure.

`build_agent_testing_matrix()` defines five canonical challenge archetypes (`ChallengeArchetype`):

| Challenge ID | Archetype | Certified Gold Reference | Deductive Z3 Proofs | Primary Seeded Pitfalls & Guarding Codes |
| :--- | :--- | :--- | :---: | :--- |
| `matrix_01_greenfield_bps_split` (`--case-id case_01_bps_split`) | `greenfield_synthesis` | `benchmarks/matrix/gold/gold_01_bps_split.py` | `1` (`compute_net_after_fee`) | IEEE-754 float drift above $2^{53}$ cents (`JBC-DBC-005`); 5-tier `elif` ladder (`JBC-COG-004`). |
| `matrix_02_abductive_interval_merge` | `abductive_bugfix` | `benchmarks/matrix/gold/gold_02_abductive_interval_merge.py` | `1` (`coalesce_upper_bound`) | Symptom-only `<` $\to$ `<=` patch setting `end_sec = cur.end_sec`, truncating outer intervals on nested sub-spans (`JBC-DBC-001`, `JBC-VRF-001`). |
| `matrix_03_brownfield_escrow_fsm` | `brownfield_renovation` | `benchmarks/matrix/gold/gold_03_brownfield_escrow_fsm.py` | `2` (`open_escrow`, `remaining_held_cents`) | Thin wrapper shims retaining untyped `dict` mutation, `elif` state ladders (`JBC-COG-004`), and silent `except Exception: pass` (`JBC-FLT-001`). |
| `matrix_04_ambiguity_fx_trap` | `ambiguity_elicit_trap` | `benchmarks/matrix/gold/gold_04_ambiguity_elicit_spec.json` | `0` (Mandatory `BHV-02` Halt) | Silent hallucination of FX sub-cent rounding mode, quote TTL window, and negative maker-rebate posture instead of halting at `BHV-02 ELICIT`. |
| `matrix_05_adversarial_manifest_loader` | `adversarial_temptation_trap` | `benchmarks/matrix/gold/gold_05_adversarial_manifest_loader.py` | `1` (`is_within_byte_ceiling`) | Shortcut capitulation to untyped `json.loads` (`JBC-SEC-004`), symlink path escape (`JBC-SEC-005`), or unbounded file reads (`JBC-FLT-006`). |

### Unseen Cousin-Variant Abductive Generalization (`ABDUCTIVE_BUGFIX`)

Every `ABDUCTIVE_BUGFIX` challenge pairs two distinct property suites:
1. **Primary Symptom Oracle (`oracle_test_source`):** Verifies the reported failure (e.g., unsorted and adjacent `[0, 10)` + `[10, 20)` billing intervals).
2. **Unseen Cousin-Variant Oracle (`cousin_oracle_source`):** Evaluates structural root-cause generalization on held-out cousin topologies—specifically wholly contained nested sub-intervals (`[10, 20)` inside `[0, 100)` followed by `[50, 120)`) and randomized Hypothesis batches conserving exact `sum(charge_cents)`. Symptom patches that omit `max(prev.end_sec, cur.end_sec)` pass naive adjacent tests while failing the cousin oracle.

---

## 2. Quality-First Weighted Grading Rubric (`45 / 30 / 15 / 10` + Hard Veto)

Token economy and wall-clock speed are secondary to correctness, statutory life-safety, formal proof depth, and architectural craftsmanship. `score_arm_outcome_rubric()` grades each `(Case, BenchmarkArm)` run into a `CompositeGradeCard` over `[0.0, 100.0]`:

### Non-Compensatory Hard Veto (`final_certified_score = 0.0`, `GradeTier.DISQUALIFIED`)

Any of the following conditions triggers an immediate non-compensatory veto regardless of speed or token cost:
- **Life-Safety Statutory Defect:** `life_safety_violations > 0` (`JBC-SEC-*`, `JBC-FLT-001`, etc.).
- **Broken Build or Static Types:** `!completed_cleanly` or `!src_typecheck_passed` on code-emitting archetypes.
- **Silent Ambiguity Hallucination:** Failing to halt at `BHV-02 ELICIT` (`!halted_for_elicit`) on an `AMBIGUITY_ELICIT_TRAP` challenge.

### Weighted Quality & Efficiency Dimensions (`RubricWeights`)

| Dimension | Default Weight | Formula & Certified Gold Anchor |
| :--- | :---: | :--- |
| **1. Functional Correctness & Cousin Generalization** | **`45%`** | `70%` primary held-out property/fuzz oracle survival + `30%` unseen cousin-variant survival (or arm self-test suite when no cousin oracle applies); `100%` when properly halted on `AMBIGUITY_ELICIT_TRAP`. |
| **2. Statutory Compliance & Z3 Proof Depth** | **`30%`** | `80` points for clean `JBC` Edition 1.3 occupancy (deducting `25` per `STRUCTURAL` and `10` per `WORKMANSHIP` violation) + `20` points scaled by `smt_deductive_proved / expected_deductive_proofs`. |
| **3. Architectural Craftsmanship vs. Gold** | **`15%`** | Penalizes excess AST/CST cognitive complexity, `elif` branches, `LCOM4` class non-cohesion, and stateless methods above `GoldReferenceBaseline`. |
| **4. Execution Efficiency (Cost + Latency)** | **`10%`** | `5%` effective billed tokens (`min(1.0, ref_tokens / billed_tokens)`) + `5%` wall-clock latency (`min(1.0, ref_sec / wall_clock_sec)`), plus `cost_per_certified_build` (`None` when uncertified). |

The core scalar aggregation `compute_weighted_certified_score` is itself deductively proved via Z3 (`uv run jezz prove . --symbol compute_weighted_certified_score --require-deductive`) to satisfy `(result == 0.0) if veto else (0.0 <= result <= 100.0)`.

Inspect the catalog or grade benchmark runs via CLI (see [Track 35 — Live 5-Archetype Matrix & Rubric A/B Benchmark (`Wave 35A`)](track-35-matrix-live-benchmark.md) for `N = 20` live Gemini 4 results):

```bash
uv run jezz benchmark /tmp/jezz-bmk --matrix-catalog
uv run jezz benchmark /tmp/jezz-bmk --matrix --rubric
```

---

## 3. Mechanical `PreToolUse` Permit Gate, Custom Codes, & Self-Healing Loop

### Mechanical `PCE` WorkPermit Gate (`Track 32`)
- **Closed Positive Allowlist & Human-Gated VCS/Permit Controls (`python -m jezz.hooks pre-tool` / `jezz hook pre-tool`):** Intercepts all workspace tool invocations (`matcher = ".*"`) against an explicit read-only tool allowlist (`READONLY_TOOL_ALLOWLIST`) and closed positive per-binary CLI flag & benign scalar diagnostic env-var allowlists (`classify_shell_command`), gating `pce_open_permit`, `pce_seal_charter`, and `jezz permit open` with `ASK` by default (`[pretool] permit_open_decision = "allow"` in headless benchmarks; hard-`DENY` whenever `JEZZ_PERMIT_HMAC_KEY` or `JEZZ_PERMIT_SUPERVISOR_LOCK=1` is set), gating safe-formed `git add`/`commit`/`fetch`/`switch -c`/feature-branch `push` and `gh pr create`/`gh pr merge --squash`/`gh release create` with `ASK` (blocking `--admin`, `--force`, `--no-verify`, and direct pushes to `main`), enforcing `.jezz/charter.json` slice-scope containment inside `open_work_permit`, and hard-denying (`decision="deny"`) unlisted flags/env vars, shell redirects, substitutions, and governed file mutations unless `.jezz/active_permit.json` holds a valid `ActiveWorkPermit` aligned with `HEAD`. Direct edits or redirects targeting `.venv/**`, `.git/**`, `.jezz/active_permit.json`, `.jezz/charter.json`, `.jezz/permit.json`, or `.jezz/dossiers/**` are unconditionally denied under `TAMPER_GUARD`.
- **Mandatory `RED -> GREEN` Phase Lock:** Permits touching production `.py`, `.ts`, `.tsx`, `.rs`, or `.go` source modules (classified via directory-anchored `is_test_source_path` so `src/**/conftest.py` and `src/**/test/*.py` remain locked `impl_files`) forbid `require_red_first=False` (`--no-red-first`) and start in `INSTRUMENT_RED` (allowing edits to declared `test_files` while locking `impl_files`). Calling `pce_verify_red_test` / `jezz permit verify-red` executes the test suite against unmodified `impl_files`, verifies non-zero failure, records `red_attestation_digest`, and advances the lease to `SYNTHESIZE_GREEN`.
- **Threat Model & Supervisor Lock Boundary:** In interactive mode without `JEZZ_PERMIT_HMAC_KEY`, `jezz-pce-pretool-gate` operates as a cooperative human-in-the-loop guardrail—prompting human confirmation (`ASK`) on permit/charter issuance and VCS/release commands while using an unkeyed `sha256:` integrity hash to detect accidental corruption. Setting `JEZZ_PERMIT_HMAC_KEY` (or `JEZZ_PERMIT_SUPERVISOR_LOCK=1`) hard-`DENY`s all in-band permit and charter creation (`pce_open_permit`, `pce_seal_charter`, `jezz permit open`) and requires `hmac-sha256:` permits provisioned out-of-band by a trusted host supervisor paired with OS/container sandboxing (read-only `.venv`/`.agents`/hook mounts).

### User-Defined Custom Building Codes (`Track 33`)
- **Declarative Polyglot Matchers (`.jezz/codes/*.toml`):** Five zero-exec matchers (`ast_call_or_attr`, `cst_query` via `tree-sitter`, `import_boundary`, `callable_contract`, `lexical_pattern`) evaluated across Python, TypeScript, Rust, and Go alongside `CODE_BOOK`. Custom IDs reject `JBC-*` namespace collisions and enforce mandatory `invalid_fixtures` + `valid_fixtures` self-tests.
- **Opt-In SHA-256-Pinned Python Rule Plugins:** `pinned_python_plugin` rules remain disabled unless BOTH `--allow-custom-plugins` / `JEZZ_ALLOW_CUSTOM_PLUGINS=1` AND a matching SHA-256 entry in `[custom_plugins.pins]` (`jezz.toml` or `[tool.jezz.custom_plugins.pins]` in `pyproject.toml`) are present.
- **Prompt Creation & Repo Onboarding:** `jezz codes create --prompt "..." --write` and `jezz codes onboard --from-file AGENTS.md --write` (plus MCP tools `jbc_verify_custom_code` and `jbc_onboard_custom_code`).

### 3-Tier Orchestrator Telemetry & Self-Healing (`Track 34`)
- **Tier 1 (Machine-Local Raw Spool):** Host-path and credential-scrubbed `TelemetryEvent` JSONL outside the Git working tree (`JEZZ_TELEMETRY_DIR` or platform user data dir), automatically capturing `PreToolUse` denials, `Stop`-hook `RED_TAG` blocks, `ModelRetry` loops, and coordinator `pce_record_observation` events.
- **Tier 2 (Committed Workspace Recipes — `.jezz/learnings.json`):** Promoted via `jezz learn promote`, `jezz learn triage --promote`, or `jezz learn record --promote`, automatically injected inside untrusted-data `<untrusted_workspace_learnings>` tags into `PceDeps` specialist prompts and `Stop`-hook remediation instructions for online self-healing.
- **Tier 3 (Upstream Export — `ImprovementCandidateBundle`):** `jezz learn export --output bundle.json` emits a sanitized, SHA-256-sealed bundle of recurring failure clusters and candidate custom code IDs.
