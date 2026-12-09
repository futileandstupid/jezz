# `jezz` — Licensure-Grade Software Building Codes, Symbolic Proofs, & Coding-Agent Framework

`jezz` (`v0.8.3`) replaces unverified prose "Spec-Driven Development" (`spec.md` / `- [x]` checklists) with **Permit-and-Contract Engineering (`PCE`)**:

1. **Complete Agent Behavior Basis ([Pillar 1](pillar-1-behavior-basis.md)):** $F_8 = 21$ atomic coding-agent behaviors verified via Kildall monotone dataflow fixed points.
2. **Enforceable Software Building Codes, Z3 SMT Proofs, & Blueprint `LVS` ([Pillar 2](pillar-2-building-codes.md), [Codebook Reference](jbc-codebook-reference.md)):** 32 machine-checkable `JBC` Edition `1.3` provisions across **Python (`.py`), TypeScript (`.ts`/`.tsx`), Rust (`.rs`), and Go (`.go`)**, bounded AST/CST $\to$ Z3 contract discharge (`jezz prove`), and switchable [Sheet `A-1` / `E-1` CAD Blueprints](interactive-blueprint.md).
3. **Permit-and-Contract Engineering ([Pillar 3A Teardown](pillar-3a-sdd-teardown.md), [Pillar 3B `PCE`](pillar-3b-pce-methodology.md)):** Reality-probed `ProjectCharter` 3-axis intake, `LotLineAssessment` shear pre-flight, and dual-digest SHA-256 + Z3 `CertificateOfOccupancy` seals.
4. **Pydantic AI & Statutory MCP Runtime ([Pillar 4](pillar-4-pydantic-ai-runtime.md), [CLI & MCP Reference](cli-and-mcp-reference.md), [Testing Matrix & Rubric](agent-testing-matrix.md)):** Typed `pydantic-graph` EFSM, mechanical `PreToolUse` `RED -> GREEN` permit gates, `.jezz/codes/*.toml` custom provisions, 3-tier self-healing telemetry, scheme-routed secret providers (`env://`, `pass://`, `op://`, `keychain://`), and 21-tool workspace-jailed `stdio` MCP gate server.

---

## Quick Navigation

- [**Framing & Ethos**](ethos.md) — Why seven-figure enterprise AI rollouts produce unmaintainable slop, and why mechanical building codes invert the leverage curve.
- [**Getting Started (`5 min`)**](getting-started.md) — Zero-config `uvx jezz inspect` / `prove` / `blueprint`, 4-language starter scaffolds, and GitHub Action setup.
- [**Interactive CAD Blueprint (`A-1` $\leftrightarrow$ `E-1`)**](interactive-blueprint.md) — Explore `jezz`'s own self-hosted compartment floor plan and wiring schematic in the browser.
- [**JBC Edition 1.3 Reference Manual (`32` Rules)**](jbc-codebook-reference.md) — Every provision, normative rule, hazard, pass criterion, and CWE/CERT/ISO/NASA lineage.
- [**Agent Testing Matrix & Quality-First Rubric (`Wave 35A`)**](agent-testing-matrix.md) & [**Live Benchmark Report**](track-35-matrix-live-benchmark.md) — Five canonical archetypes, `45/30/15/10` + hard-veto rubric (`10/10` `GOLD` `PCE` vs. `4/10` `DISQUALIFIED` `SDD`), `PreToolUse` permit gate, custom codes, and 3-tier learnings.
- [**Ecosystem Landscape Comparison**](landscape-comparison.md) — `jezz` compared against `spec-kit`, `OpenSpec`, `Kiro`, `Tessl`, `Tach`, `LikeC4`, `Dafny`, `Verus`, and `Lean 4`.
- [**Technical White Paper**](whitepaper.md) & [**Primary-Source Bibliography**](references.md) — Full mathematical derivations and empirical evaluation across `569` controlled A/B builds (`Tracks 4, 10, & 21`, plus `20` 5-archetype matrix builds in `Wave 35A` and `10` `Track 7` cache-ablation builds; including `432` stochastic multi-trial Gemini 4 builds across `Waves 21C, 21D, & 21E` with seeded held-out property oracles and `432` persisted workspaces/SHA-256 transcripts plus `48` archived `Wave 21B` Claude 5.5 builds) and `8.27M` 40-SHA-pinned brownfield LOC (`896.7K` LOC across `11` repos in `--tier full` + `7.37M` LOC in `kirodotdev/KiroCrew` in `--tier monorepo`).
