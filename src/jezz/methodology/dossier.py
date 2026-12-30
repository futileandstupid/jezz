"""Pillar 3 (PCE): EngineeringDossier and deterministic 5-phase polyglot occupancy auditor."""

import json
from collections.abc import Mapping, Sequence
from datetime import date
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final

import icontract
from pydantic import BaseModel, Field

from jezz.behaviors.graph import BehaviorGraph, verify_behavior_graph
from jezz.behaviors.taxonomy import BehaviorKind
from jezz.codes.blueprint import BlueprintGraph, extract_blueprint
from jezz.codes.blueprint_lvs import verify_blueprint_lvs
from jezz.codes.inspector import BuildingInspector, compute_units_digest
from jezz.codes.permits import CertificateOfOccupancy, CodePermit, InspectionReport
from jezz.codes.polyglot_ir import InspectedUnit, PolyglotUnit
from jezz.codes.smt import ContractProofStatus, prove_workspace_contracts
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    LoopBudget,
    ShortText,
    jezz_callable,
    read_bounded_text,
)
from jezz.methodology.mandate import EngineeringMandate, PcePhase

_PHASE_RANK: Final[Mapping[PcePhase, int]] = MappingProxyType(
    {
        PcePhase.MANDATE: 0,
        PcePhase.PERMIT: 1,
        PcePhase.CONTRACT: 2,
        PcePhase.CONSTRUCTION: 3,
        PcePhase.OCCUPANCY: 4,
    }
)
_PREDECESSOR_PHASE: Final[Mapping[PcePhase, PcePhase]] = MappingProxyType(
    {
        PcePhase.MANDATE: PcePhase.MANDATE,
        PcePhase.PERMIT: PcePhase.MANDATE,
        PcePhase.CONTRACT: PcePhase.PERMIT,
        PcePhase.CONSTRUCTION: PcePhase.CONTRACT,
        PcePhase.OCCUPANCY: PcePhase.CONSTRUCTION,
    }
)


class DossierViolationCode(StrEnum):
    """Canonical failure codes when an EngineeringDossier fails PCE phase-gate audit."""

    UNRESOLVED_AMBIGUITIES = "unresolved_ambiguities"
    INVALID_BEHAVIOR_GRAPH = "invalid_behavior_graph"
    MISSING_CONTRACT_STAGE = "missing_contract_stage"
    UNBOUND_INVARIANT_SYMBOL = "unbound_invariant_symbol"
    UNDECLARED_WRITE_MUTATION = "undeclared_write_mutation"
    UNINSPECTED_PERMIT_CODES = "uninspected_permit_codes"
    INSPECTION_RED_TAG = "inspection_red_tag"
    INVALID_OCCUPANCY_SEAL = "invalid_occupancy_seal"
    BLUEPRINT_LVS_MISMATCH = "blueprint_lvs_mismatch"
    SMT_CONTRACT_FAILURE = "smt_contract_failure"


class DossierViolation(BaseModel):
    """Single cited PCE methodology violation blocking occupancy."""

    model_config = STRICT_FROZEN_CONFIG

    code: DossierViolationCode
    phase: PcePhase
    message: ShortText
    remediation: ShortText


class EngineeringDossier(BaseModel):
    """Complete auditable work package uniting Mandate, Permit, BehaviorGraph, and Seal."""

    model_config = STRICT_FROZEN_CONFIG

    mandate: EngineeringMandate
    permit: CodePermit
    behavior_graph: BehaviorGraph
    mutated_files: Annotated[frozenset[IdentifierStr], Field(max_length=1024)] = frozenset()
    ratchet_scoped: bool = False
    require_smt_verification: bool = False
    target_blueprint: BlueprintGraph | None = None
    inspection_report: InspectionReport
    certificate: CertificateOfOccupancy | None = None


class DossierAuditReport(BaseModel):
    """Deterministic PCE audit verdict proving I |=_PCE M across all five phases."""

    model_config = STRICT_FROZEN_CONFIG

    mandate_id: IdentifierStr
    highest_verified_phase: PcePhase
    is_occupancy_sealed: bool
    verified_symbols: Annotated[tuple[IdentifierStr, ...], Field(max_length=256)]
    violations: Annotated[tuple[DossierViolation, ...], Field(max_length=512)]

    @jezz_callable
    def to_markdown(self) -> BoundedText:
        """Render a structured Markdown PCE Dossier Audit Report."""
        status = "OCCUPANCY_SEALED" if self.is_occupancy_sealed else "BLOCKED"
        lines = [
            f"# PCE Dossier Audit — `{self.mandate_id}`",
            f"- **Status:** `{status}`",
            f"- **Highest Verified Phase:** `{self.highest_verified_phase.upper()}`",
            f"- **Grounded Invariant Symbols:** `{len(self.verified_symbols)}`",
            f"- **Violations:** `{len(self.violations)}`",
        ]
        if self.violations:
            lines.extend(["", "## Cited Phase Violations"])
            for v in self.violations:
                lines.append(
                    f"- **[{v.phase.upper()}] `{v.code}`**: {v.message} — "
                    f"*Remediation:* {v.remediation}"
                )
        return "\n".join(lines)


def _add_qualified_symbol(
    symbols: set[str],
    prefix: str,
    src_prefix: str,
    name: str,
) -> None:
    symbols.add(name[:256])
    rust_name = name.replace(".", "::")
    symbols.add(rust_name[:256])
    if prefix:
        dot_full = f"{prefix}{name}"
        symbols.add(dot_full[:256])
        symbols.add(dot_full.replace(".", "::")[:256])
    if src_prefix:
        symbols.add(f"{src_prefix}{name}"[:256])


def _extract_polyglot_unit_symbols(unit: PolyglotUnit, symbols: set[str]) -> None:
    norm_mod = unit.module_name.replace("/", ".")
    prefix = f"{norm_mod}." if norm_mod else ""
    leaf_mod = norm_mod.rsplit(".", maxsplit=1)[-1] if "." in norm_mod else ""
    leaf_prefix = f"{leaf_mod}." if leaf_mod else ""
    src_prefix = f"src.{prefix}" if (prefix and unit.file_path.startswith("src/")) else ""
    for decl in unit.types:
        _add_qualified_symbol(symbols, prefix, src_prefix, decl.name)
        if leaf_prefix:
            _add_qualified_symbol(symbols, leaf_prefix, "", decl.name)
    for fn in unit.callables:
        _add_qualified_symbol(symbols, prefix, src_prefix, fn.name)
        _add_qualified_symbol(symbols, prefix, src_prefix, fn.qualname)
        if leaf_prefix:
            _add_qualified_symbol(symbols, leaf_prefix, "", fn.name)
            _add_qualified_symbol(symbols, leaf_prefix, "", fn.qualname)


@jezz_callable
def extract_compiled_symbols(
    units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)],
) -> frozenset[IdentifierStr]:
    """Extract all compiled type and callable symbols across Python, TS, Rust, and Go ``units``."""
    symbols: set[str] = set()
    for unit in units:
        if isinstance(unit, PolyglotUnit):
            _extract_polyglot_unit_symbols(unit, symbols)
            continue
        prefix = f"{unit.module_name}." if unit.module_name else ""
        src_prefix = f"src.{prefix}" if (prefix and unit.file_path.startswith("src/")) else ""
        for cls_node in unit.classes:
            _add_qualified_symbol(symbols, prefix, src_prefix, cls_node.name)
        for ctx in unit.callables:
            _add_qualified_symbol(symbols, prefix, src_prefix, ctx.node.name)
            _add_qualified_symbol(symbols, prefix, src_prefix, ctx.qualname)
    return frozenset(symbols)


def _check_mandate_and_topology(dossier: EngineeringDossier) -> list[DossierViolation]:
    violations: list[DossierViolation] = []
    if dossier.mandate.requires_elicitation:
        violations.append(
            DossierViolation(
                code=DossierViolationCode.UNRESOLVED_AMBIGUITIES,
                phase=PcePhase.MANDATE,
                message=(
                    f"Mandate '{dossier.mandate.mandate_id}' retains "
                    f"{len(dossier.mandate.open_ambiguities)} unresolved ambiguity item(s)."
                ),
                remediation="Halt at BHV-02 ELICIT and resolve ambiguities via BHV-01 FRAME.",
            )
        )

    graph_report = verify_behavior_graph(dossier.behavior_graph)
    if not graph_report.is_valid:
        first_msg = graph_report.violations[0].message
        violations.append(
            DossierViolation(
                code=DossierViolationCode.INVALID_BEHAVIOR_GRAPH,
                phase=PcePhase.PERMIT,
                message=f"BehaviorGraph '{dossier.behavior_graph.name}' invalid: {first_msg}",
                remediation="Repair BehaviorGraph transitions and Kildall dominance laws.",
            )
        )

    kinds = dossier.behavior_graph.distinct_kinds()
    if BehaviorKind.SYNTHESIZE in kinds and not (
        kinds & {BehaviorKind.SPECIFY, BehaviorKind.INSTRUMENT}
    ):
        violations.append(
            DossierViolation(
                code=DossierViolationCode.MISSING_CONTRACT_STAGE,
                phase=PcePhase.CONTRACT,
                message="Graph executes SYNTHESIZE without SPECIFY or INSTRUMENT contract nodes.",
                remediation="Encode executable schemas/contracts (SPECIFY/INSTRUMENT) first.",
            )
        )
    return violations


def _expected_mandate_symbols(mandate: EngineeringMandate) -> tuple[str, ...]:
    ordered: list[str] = [inv.verification_symbol for inv in mandate.invariants]
    for scope in mandate.write_scopes:
        for sym in scope.contract_symbols:
            if sym not in ordered:
                ordered.append(sym)
    return tuple(ordered)


def _check_symbol_and_scope_grounding(
    dossier: EngineeringDossier,
    compiled_symbols: frozenset[str],
) -> tuple[list[str], list[DossierViolation]]:
    violations: list[DossierViolation] = []
    verified: list[str] = []

    for sym in _expected_mandate_symbols(dossier.mandate):
        if sym in compiled_symbols or sym.replace("::", ".") in compiled_symbols:
            verified.append(sym)
            continue
        violations.append(
            DossierViolation(
                code=DossierViolationCode.UNBOUND_INVARIANT_SYMBOL,
                phase=PcePhase.CONTRACT,
                message=f"Mandate contract/invariant symbol '{sym}' is absent from compiled AST.",
                remediation=f"Implement executable schema, callable, or test '{sym}' in source.",
            )
        )

    allowed_mutations = set(dossier.mandate.authorized_files()) | set(
        dossier.mandate.authorized_manifest_files()
    )
    unauthorized = sorted(dossier.mutated_files - allowed_mutations)
    if unauthorized:
        violations.append(
            DossierViolation(
                code=DossierViolationCode.UNDECLARED_WRITE_MUTATION,
                phase=PcePhase.CONSTRUCTION,
                message=f"Mutated file(s) outside declared ModuleWriteScopes: {unauthorized}.",
                remediation="Revert out-of-scope edits or amend mandate via FRAME/DECOMPOSE.",
            )
        )
    return verified, violations


def _check_blueprint_seal_and_lvs(
    dossier: EngineeringDossier,
    digest_units: Sequence[InspectedUnit],
) -> list[DossierViolation]:
    violations: list[DossierViolation] = []
    cert = dossier.certificate
    if cert is not None and cert.blueprint_netlist_digest is not None:
        actual_netlist = extract_blueprint(digest_units, profile=dossier.permit.profile)
        if cert.blueprint_netlist_digest != actual_netlist.netlist_digest:
            violations.append(
                DossierViolation(
                    code=DossierViolationCode.INVALID_OCCUPANCY_SEAL,
                    phase=PcePhase.OCCUPANCY,
                    message=(
                        "CertificateOfOccupancy blueprint_netlist_digest mismatches physical "
                        "boundary netlist."
                    ),
                    remediation="Re-issue CertificateOfOccupancy over current blueprint netlist.",
                )
            )
    if dossier.target_blueprint is not None:
        pinned_ids = {ip.invariant_id for ip in dossier.target_blueprint.invariant_pins}
        bindings = tuple(
            (inv.invariant_id, inv.verification_symbol)
            for inv in dossier.mandate.invariants
            if inv.invariant_id in pinned_ids
        )
        actual_bp = extract_blueprint(
            digest_units,
            profile=dossier.permit.profile,
            invariant_bindings=bindings,
        )
        lvs = verify_blueprint_lvs(actual_bp, dossier.target_blueprint)
        if not lvs.is_lvs_clean:
            first = lvs.defects[0]
            violations.append(
                DossierViolation(
                    code=DossierViolationCode.BLUEPRINT_LVS_MISMATCH,
                    phase=PcePhase.OCCUPANCY,
                    message=f"Blueprint LVS {first.kind} ({first.layer}): {first.message}",
                    remediation=first.remediation,
                )
            )
    return violations


def _check_smt_seal_and_obligations(
    dossier: EngineeringDossier,
    digest_units: Sequence[InspectedUnit],
) -> list[DossierViolation]:
    cert = dossier.certificate
    need_smt = dossier.require_smt_verification or (
        cert is not None and cert.smt_proof_digest is not None
    )
    if not need_smt:
        return []
    smt_rep = prove_workspace_contracts(digest_units)
    violations: list[DossierViolation] = []
    if (
        cert is not None
        and cert.smt_proof_digest is not None
        and (
            cert.smt_proof_digest != smt_rep.proof_digest
            or cert.proved_deductive_count != smt_rep.proved_deductive_count
        )
    ):
        violations.append(
            DossierViolation(
                code=DossierViolationCode.INVALID_OCCUPANCY_SEAL,
                phase=PcePhase.OCCUPANCY,
                message=(
                    "CertificateOfOccupancy smt_proof_digest or proved_deductive_count "
                    "mismatches workspace SMT proof report."
                ),
                remediation="Re-issue CertificateOfOccupancy over current Z3 proof report.",
            )
        )
    if smt_rep.has_failures:
        bad = next(
            r
            for r in smt_rep.results
            if r.status
            in {ContractProofStatus.VACUOUS_CONTRACT, ContractProofStatus.COUNTEREXAMPLE_FOUND}
        )
        violations.append(
            DossierViolation(
                code=DossierViolationCode.SMT_CONTRACT_FAILURE,
                phase=PcePhase.OCCUPANCY,
                message=f"SMT failure on '{bad.symbol}' ({bad.status}): {bad.detail}",
                remediation="Repair vacuous contract or fix implementation counterexample.",
            )
        )
    return violations


def _check_inspection_and_occupancy(
    dossier: EngineeringDossier,
    units: Sequence[InspectedUnit],
) -> list[DossierViolation]:
    violations: list[DossierViolation] = []
    uninspected = sorted(
        dossier.permit.bound_code_ids - set(dossier.inspection_report.effective_code_ids)
    )
    if uninspected:
        violations.append(
            DossierViolation(
                code=DossierViolationCode.UNINSPECTED_PERMIT_CODES,
                phase=PcePhase.OCCUPANCY,
                message=f"Permit codes omitted from InspectionReport: {uninspected}.",
                remediation="Run inspect_final() against the full bound CodePermit.",
            )
        )

    if not dossier.inspection_report.is_occupiable:
        violations.append(
            DossierViolation(
                code=DossierViolationCode.INSPECTION_RED_TAG,
                phase=PcePhase.OCCUPANCY,
                message=(
                    f"BuildingInspector issued RED_TAG with "
                    f"{len(dossier.inspection_report.unwaived_violations())} violation(s)."
                ),
                remediation="Execute BHV-20 REVERT, record falsified path, and remediate.",
            )
        )

    sealed_paths = set(dossier.mandate.authorized_files()) | set(dossier.mutated_files)
    digest_units = (
        tuple(u for u in units if u.file_path in sealed_paths)
        if dossier.ratchet_scoped
        else tuple(units)
    )
    expected_digest = compute_units_digest(digest_units) if digest_units else ""
    cert = dossier.certificate
    if (
        cert is None
        or cert.permit_id != dossier.permit.permit_id
        or cert.artifact_digest != expected_digest
        or not cert.verify_seal()
    ):
        violations.append(
            DossierViolation(
                code=DossierViolationCode.INVALID_OCCUPANCY_SEAL,
                phase=PcePhase.OCCUPANCY,
                message="CertificateOfOccupancy is missing or mismatches permit/artifact digest.",
                remediation="Issue fresh CertificateOfOccupancy over current workspace units.",
            )
        )
        return violations
    violations.extend(_check_blueprint_seal_and_lvs(dossier, digest_units))
    violations.extend(_check_smt_seal_and_obligations(dossier, digest_units))
    return violations


def _resolve_highest_phase(violations: Sequence[DossierViolation]) -> PcePhase:
    if not violations:
        return PcePhase.OCCUPANCY
    earliest_failed = min(violations, key=lambda v: _PHASE_RANK[v.phase]).phase
    return _PREDECESSOR_PHASE[earliest_failed]


@icontract.ensure(lambda result: result.is_occupancy_sealed == (len(result.violations) == 0))
@jezz_callable
def audit_pce_dossier(
    dossier: EngineeringDossier,
    units: Annotated[Sequence[InspectedUnit], Field(min_length=1, max_length=100_000)],
) -> DossierAuditReport:
    """Verify all five Permit-and-Contract Engineering (PCE) gates on ``dossier``."""
    compiled = extract_compiled_symbols(units)
    verified_syms, contract_violations = _check_symbol_and_scope_grounding(dossier, compiled)
    all_violations = [
        *_check_mandate_and_topology(dossier),
        *contract_violations,
        *_check_inspection_and_occupancy(dossier, units),
    ]
    return DossierAuditReport(
        mandate_id=dossier.mandate.mandate_id,
        highest_verified_phase=_resolve_highest_phase(all_violations),
        is_occupancy_sealed=(len(all_violations) == 0),
        verified_symbols=tuple(verified_syms),
        violations=tuple(all_violations),
    )


_SCAFFOLD_SKIP_DIRS: Final[frozenset[str]] = frozenset(
    {
        "node_modules",
        "target",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        "dist",
        ".git",
    }
)

RULES_AGENTS_MD: Final[str] = """# Jezz Statutory Engineering Rules (JBC v1.3 & PCE)

## Methodology & Mechanical Permit Enforcement
- Govern engineering work via **Permit-and-Contract Engineering (`PCE`)**.
- Never frame deliverables around Agile ceremonies, persona user stories (`As a ..., I want ...`),
  or Markdown task checklists (`- [ ]`). Express requirements as falsifiable `DomainInvariant`s
  and disjoint `ModuleWriteScope`s.
- **Mandatory PreToolUse Permit Lease:** Governed source mutations are mechanically gated by
  `jezz-pce-pretool-gate`. Before editing governed files, open an integrity-hashed
  `ActiveWorkPermit` via `pce_open_permit` (`pce_permit_status` checks active state; after
  `pce_start_intake` + `pce_seal_charter` on greenfield/multi-slice visions), author failing
  reproduction/property tests in `test_files`, attest failure via `pce_verify_red_test` to
  unlock `SYNTHESIZE_GREEN`, and seal via `pce_seal_permit`.
- **Supervised Permit & VCS Governance:** `pce_open_permit`, `pce_seal_charter`, and
  `jezz permit open` prompt `ASK` by default unless `[pretool] permit_open_decision = "allow"` is
  configured, and hard-`DENY` whenever `JEZZ_PERMIT_HMAC_KEY` or `JEZZ_PERMIT_SUPERVISOR_LOCK=1`
  is set. `git add`, `git commit`, `git push`, `gh pr create`, `gh pr merge`, and
  `gh release create` require human `ASK` confirmation, with bot-identity PR separation on `main`.
- Never hardcode filesystem paths (`JBC-SEC-006`). Calculate every path dynamically from known
  file, package, or injected root anchors (`Path(__file__).resolve()`, `importlib.resources`,
  `tmp_path` / `tempfile`, or `ContainedPath.from_parts(anchor, rel)`).

## Statutory Verification Workflow
- Before writing or editing non-trivial source modules (`.py`, `.ts`, `.tsx`, `.rs`, `.go`),
  dry-run candidate source buffers in memory via MCP tool `jbc_preview_source` (`0` unwaived
  `RED_TAG` violations, including whole-workspace `JBC-COG-003` / `JBC-COG-006` topology,
  encapsulation, custom codes, and inter-procedural call-flow checks) and verify contract
  non-vacuity and deductive postconditions via `jbc_prove_contracts`.
- Use `jbc_get_code`, `jbc_list_codes`, `jbc_verify_custom_code`, `jbc_onboard_custom_code`,
  `jbc_assess_lot_line`, `jbc_extract_blueprint`, `jbc_verify_blueprint_lvs`,
  `jbc_prove_contracts`, `jbc_verify_behavior_graph`, `jbc_audit_dossier`,
  `pce_record_observation`, or `jbc_query_ast_graph` to inspect normative/custom codes,
  lot-line shear, `LVS` blueprints, Z3 proofs, behavior graphs, dossiers, and learnings.
- Before ending any turn that modifies governed source files, seal the active permit via
  `pce_seal_permit`, verify clean occupancy via `jbc_inspect_differential`, and run workspace
  dynamic gates (`uv run pytest`, `uv run mypy .`, `uv run ruff check .` for Python;
  `tsc`/`vitest`, `cargo test`, or `go test` for polyglot modules).
"""

PCE_SKILL_MD: Final[str] = """---
name: pce
description: >-
  Executes the 5-phase Permit-and-Contract Engineering (PCE) workflow and enforces Jezz Software
  Building Code (JBC Edition 1.3 + custom codes) occupancy gates across Python, TypeScript, Rust,
  and Go. Activate when eliciting project charters, opening work permits, authoring custom codes,
  writing or renovating code under JBC governance, or auditing PCE engineering dossiers.
---

# Permit-and-Contract Engineering (`PCE`) Runbook

Execute engineering tasks through the five statutory `PCE` phases rather than unverified prose
specifications.

## Mode 1: Interactive Co-Engineering via `jezz` MCP Tools

1. **Phase 0/I — Charter & Mandate (`BHV-05` / `BHV-01 FRAME` / `BHV-02 ELICIT`):**
   - For greenfield or multi-slice project visions, run `pce_start_intake` to capture workspace,
     CLI, and package reality (`RealityProbeEvidence`), interview the user across all three
     mandatory axes (`domain_ontology`, `hazard_mutation_policy`, `scope_and_exclusions`), and
     seal a topologically ordered permit queue via `pce_seal_charter` before mutating code.
   - Establish falsifiable invariants (`INV-001`, ...) mapped to concrete AST/CST verification
     symbols and pairwise-disjoint `ModuleWriteScope`s; evaluate package/compartment placement
     with `jbc_assess_lot_line` when introducing new capabilities.
2. **Phase II — WorkPermit Lease (`BHV-03 BIND_CODES` / `BHV-04 INSPECT_CODE`):**
   - Open an `ActiveWorkPermit` via `pce_open_permit` (`jezz permit open`; query state with
     `pce_permit_status`) to unlock `test_files` under `PreToolUse` enforcement. Inspect
     baseline compliance with `jbc_inspect_workspace`, `jbc_inspect_differential`,
     `jbc_extract_blueprint`, or `jbc_query_ast_graph`.
3. **Phase III — Contract & `RED` Instrumentation (`BHV-14 SPECIFY` / `BHV-15 INSTRUMENT`):**
   - Follow archetype bifurcation (`build_abductive_bugfix_graph` reproduction-first `RED` proof on
     defects vs. `build_greenfield_contract_first_graph` contract + property-suite synthesis).
   - Author deterministic reproduction or property tests inside permitted `test_files` and call
     `pce_verify_red_test` (`jezz permit verify-red`) to attest `RED` failure against unmodified
     `HEAD` prior to mutating implementation files (`impl_files`).
   - Validate candidate `.py`, `.ts`, `.tsx`, `.rs`, and `.go` buffers in memory with
     `jbc_preview_source` and verify Z3 contract non-vacuity via `jbc_prove_contracts`.
4. **Phase IV — Scoped Construction (`BHV-16 SYNTHESIZE` / `BHV-17 REFACTOR`):**
   - Implement or refactor strictly within authorized `ModuleWriteScope`s; record orchestrator
     observations or subagent prompt drift via `pce_record_observation`.
5. **Phase V — Occupancy Seal (`BHV-18` / `BHV-19` / `BHV-21`):**
   - Seal the active permit via `pce_seal_permit` (`jezz permit seal`), confirm zero unwaived
     `JBC` + custom code violations via `jbc_inspect_differential`, deductive Z3 contract proofs
     via `jbc_prove_contracts`, and audit full 5-phase dossiers/graphs via `jbc_audit_dossier`
     and `jbc_verify_behavior_graph` alongside dynamic ecosystem gates.

## Mode 2: Autonomous `jezz` CLI Delegation

- **Workspace Bootstrap & Polyglot Starter Scaffolds:**
  `uv run jezz init <repo> [--scaffold python|typescript|rust|go] [--pre-commit]`
- **Stateful WorkPermit Lifecycle:**
  `uv run jezz permit status|open|verify-red|seal <repo>`
- **Custom Building Codes (Authoring, Verification, & Onboarding):**
  `uv run jezz codes list|verify|create|onboard <repo>`
- **Orchestrator Telemetry & Self-Healing Learnings:**
  `uv run jezz learn record|triage|promote|export <repo>`
- **Polyglot Z3 Symbolic Contract Discharge:**
  `uv run jezz prove <repo> [--target-dir <subpath>] [--symbol <name>] [--require-deductive]`
- **Blueprint CAD Viewer & Coarse-Grained LVS Gate:**
  `uv run jezz blueprint <repo> [--write-html blueprint.html] [--write-json blueprint.json]`
- **Controlled Benchmark & Weighted Rubric Matrix:**
  `uv run jezz benchmark <work_dir> [--language python|typescript|rust|go|all] [--rubric]`
"""


@jezz_callable
def write_or_skip_contained(
    anchor_dir: Path,
    rel_path: IdentifierStr,
    content: BoundedText,
    *,
    overwrite: bool,
    executable: bool = False,
) -> tuple[bool, BoundedText]:
    """Write ``content`` to ``anchor_dir/rel_path`` unless already present without ``overwrite``."""
    target = ContainedPath.from_parts(anchor_dir, rel_path)
    display = str(target.resolved_path)
    if target.resolved_path.exists() and not overwrite:
        return False, display
    target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    with target.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(content)
    if executable:
        target.resolved_path.chmod(0o755)
    return True, display


@jezz_callable
def materialize_scaffold_files(
    template_dir: Path, resolved_repo: Path, *, overwrite: bool
) -> tuple[tuple[BoundedText, ...], tuple[BoundedText, ...]]:
    """Copy starter scaffold files from ``template_dir`` into ``resolved_repo``."""
    written, skipped = list[str](), list[str]()
    budget = LoopBudget(max_steps=4096)
    for src_path in sorted(template_dir.rglob("*")):
        budget.tick()
        rel_parts = src_path.relative_to(template_dir).parts
        if not src_path.is_file() or any(part in _SCAFFOLD_SKIP_DIRS for part in rel_parts):
            continue
        rel_posix = "/".join(rel_parts)
        content = read_bounded_text(ContainedPath.from_parts(template_dir, rel_posix))
        did_write, full_str = write_or_skip_contained(
            resolved_repo, rel_posix, content, overwrite=overwrite
        )
        (written if did_write else skipped).append(full_str)
    return tuple(written), tuple(skipped)


@jezz_callable
def maybe_bootstrap_pyproject_stanza(
    resolved_repo: Path, default_model: IdentifierStr
) -> tuple[bool, BoundedText | None]:
    """Append ``[tool.jezz.models]`` to ``pyproject.toml`` when absent and no ``jezz.toml``."""
    pyproject = ContainedPath.from_parts(resolved_repo, "pyproject.toml")
    if (
        ContainedPath.from_parts(resolved_repo, "jezz.toml").resolved_path.is_file()
        or not pyproject.resolved_path.is_file()
    ):
        return False, None
    existing = read_bounded_text(pyproject)
    if "[tool.jezz" in existing:
        return False, None
    sep = "" if existing.endswith("\n") else "\n"
    stanza = f'{sep}\n[tool.jezz.models]\ndefault = "{default_model}"\n'
    with pyproject.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(existing + stanza)
    return True, str(pyproject.resolved_path)


@jezz_callable
def install_git_pre_commit_hook(
    repo: Path, *, overwrite: bool
) -> tuple[bool, BoundedText | None, BoundedText | None]:
    """Install ``.git/hooks/pre-commit`` running ``jezz inspect --staged`` when ``.git`` exists."""
    if not ContainedPath.from_parts(repo, ".git").resolved_path.is_dir():
        return False, None, None
    script = (
        "#!/bin/sh\n"
        "# Statutory JBC Differential Occupancy Ratchet (dynamically anchored to repo root)\n"
        'HOOK_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n'
        'REPO_ROOT="$(CDPATH= cd -- "$HOOK_DIR/../.." && pwd)"\n'
        'JEZZ_BIN="$REPO_ROOT/.venv/bin/jezz"\n'
        '[ -x "$JEZZ_BIN" ] || JEZZ_BIN=jezz\n'
        'exec "$JEZZ_BIN" inspect "$REPO_ROOT" --staged\n'
    )
    did_write, path_str = write_or_skip_contained(
        repo, ".git/hooks/pre-commit", script, overwrite=overwrite, executable=True
    )
    return (True, path_str, None) if did_write else (False, None, path_str)


_DYNAMIC_PLUGIN_WORKSPACE_PREFIX: Final[str] = (
    'if [ -n "${PLUGIN_ROOT:-}" ]; then '
    'REPO_ROOT="$(CDPATH= cd -- "$PLUGIN_ROOT/../../.." 2>/dev/null && pwd)" || exit 2; '
    'else REPO_ROOT="$(pwd)" || exit 2; fi; '
    '[ -n "$REPO_ROOT" ] && [ -f "$REPO_ROOT/.agents/plugins/jezz/plugin.json" ] || exit 2; '
    'PY_BIN="$REPO_ROOT/.venv/bin/python"; '
    'JEZZ_BIN="$REPO_ROOT/.venv/bin/jezz"; '
    'if [ ! -f "$JEZZ_BIN" ] || [ ! -x "$JEZZ_BIN" ]; then '
    'JEZZ_BIN="$(command -v jezz 2>/dev/null || true)"; fi; '
)


def _build_workspace_hook_cmd(hook_event: str) -> str:
    return (
        f"{_DYNAMIC_PLUGIN_WORKSPACE_PREFIX}"
        f'if [ -f "$PY_BIN" ] && [ -x "$PY_BIN" ]; then '
        f'OUT="$("$PY_BIN" -m jezz.hooks {hook_event} --root "$REPO_ROOT")" || exit 2; '
        f'elif [ -n "$JEZZ_BIN" ] && [ -f "$JEZZ_BIN" ] && [ -x "$JEZZ_BIN" ]; then '
        f'OUT="$("$JEZZ_BIN" hook {hook_event} --root "$REPO_ROOT")" || exit 2; '
        f"else exit 2; fi; "
        'case "$OUT" in {*\'"decision"\'*}) printf \'%s\\n\' "$OUT" ;; *) exit 2 ;; esac'
    )


def _build_global_hook_cmd(hook_event: str) -> str:
    return (
        'JEZZ_BIN="$(command -v jezz 2>/dev/null || true)"; '
        '[ -n "$JEZZ_BIN" ] && [ -f "$JEZZ_BIN" ] && [ -x "$JEZZ_BIN" ] || exit 2; '
        f'OUT="$("$JEZZ_BIN" hook {hook_event} --require-marker)" || exit 2; '
        'case "$OUT" in {*\'"decision"\'*}) printf \'%s\\n\' "$OUT" ;; *) exit 2 ;; esac'
    )


_ISOLATED_PRETOOL_WORKSPACE_CMD: Final[str] = _build_workspace_hook_cmd("pre-tool")
_ISOLATED_STOP_WORKSPACE_CMD: Final[str] = _build_workspace_hook_cmd("stop")
_DEFAULT_STOP_PERMIT_RELPATH: Final[str] = ".jezz/permit.json"
_MAX_STOP_HOOK_FINDINGS: Final[int] = 10


def _build_mcp_config_json(*, is_workspace: bool) -> str:
    ws_cmd = (
        f"{_DYNAMIC_PLUGIN_WORKSPACE_PREFIX}"
        'if [ -n "$JEZZ_BIN" ] && [ -f "$JEZZ_BIN" ] && [ -x "$JEZZ_BIN" ]; then '
        'exec "$JEZZ_BIN" mcp --root "$REPO_ROOT"; '
        'elif [ -f "$PY_BIN" ] && [ -x "$PY_BIN" ]; then '
        'exec "$PY_BIN" -m jezz mcp --root "$REPO_ROOT"; '
        "else exit 2; fi"
    )
    entry = (
        {"command": "sh", "args": ["-c", ws_cmd]}
        if is_workspace
        else {"command": "jezz", "args": ["mcp"]}
    )
    return json.dumps({"mcpServers": {"jezz": entry}}, indent=2) + "\n"


def _build_hooks_json(*, is_workspace: bool, hook_matcher: str) -> str:
    stop_c = _ISOLATED_STOP_WORKSPACE_CMD if is_workspace else _build_global_hook_cmd("stop")
    pre_c = _ISOLATED_PRETOOL_WORKSPACE_CMD if is_workspace else _build_global_hook_cmd("pre-tool")
    pre_h = {"type": "command", "command": pre_c, "timeout": 10}
    payload = {
        "jezz-pce-pretool-gate": {"PreToolUse": [{"matcher": hook_matcher, "hooks": [pre_h]}]},
        "jezz-jbc-stop-gate": {"Stop": [{"type": "command", "command": stop_c, "timeout": 15}]},
    }
    return json.dumps(payload, indent=2) + "\n"


@jezz_callable
def install_plugin_bundle_files(
    plugin_dir: Path,
    *,
    is_workspace: bool,
    overwrite: bool,
    repo_url: BoundedText,
    hook_matcher: IdentifierStr,
) -> tuple[tuple[BoundedText, ...], tuple[BoundedText, ...]]:
    """Materialize the five Antigravity ``jezz`` plugin bundle files under ``plugin_dir``."""
    plugin_dir.mkdir(parents=True, exist_ok=True)
    files = (
        ("plugin.json", json.dumps({"name": "jezz", "repository": repo_url}, indent=2) + "\n"),
        ("mcp_config.json", _build_mcp_config_json(is_workspace=is_workspace)),
        ("hooks.json", _build_hooks_json(is_workspace=is_workspace, hook_matcher=hook_matcher)),
        ("rules/AGENTS.md", RULES_AGENTS_MD),
        ("skills/pce/SKILL.md", PCE_SKILL_MD),
    )
    written, skipped = list[str](), list[str]()
    for rel_name, text in files:
        did_write, full_str = write_or_skip_contained(
            plugin_dir, rel_name, text, overwrite=overwrite
        )
        (written if did_write else skipped).append(full_str)
    return tuple(written), tuple(skipped)


def _load_stop_hook_permit(repo_root: Path, explicit_permit: Path | None) -> CodePermit | None:
    from jezz.codes.discovery import load_contained_permit

    if explicit_permit is not None:
        resolved = explicit_permit.resolve()
        contained = ContainedPath.from_parts(resolved.parent, resolved.name)
        return load_contained_permit(contained)
    default_permit = ContainedPath.from_parts(repo_root, _DEFAULT_STOP_PERMIT_RELPATH)
    if default_permit.resolved_path.is_file():
        return load_contained_permit(default_permit)
    return None


def _inspect_stop_workspace_changes(
    repo_root: Path,
    units: tuple[InspectedUnit, ...],
    inspector: BuildingInspector,
    permit: CodePermit | None,
    reference_date: date | None,
) -> InspectionReport | None:
    from jezz.codes.ratchet import (
        DiffBaseMode,
        DifferentialScope,
        GitDiffError,
        inspect_differential_rough_in,
        resolve_git_changed_paths,
    )

    try:
        changed = resolve_git_changed_paths(repo_root, base_ref="HEAD", include_untracked=True)
    except GitDiffError:
        return inspector.inspect_rough_in(units, permit=permit, reference_date=reference_date)
    if not changed:
        return None
    scope = DifferentialScope(
        changed_paths=changed,
        diff_mode=DiffBaseMode.GIT_REF,
        base_ref="HEAD",
        reference_date=reference_date,
    )
    return inspect_differential_rough_in(inspector, units, scope, permit=permit).report


@jezz_callable
def inspect_stop_hook_workspace(
    repo_root: Path,
    explicit_permit: Path | None = None,
    as_of: ShortText | None = None,
) -> tuple[InspectionReport | None, BoundedText | None]:
    """Discover workspace units and run differential JBC Stop-gate inspection."""
    from jezz.codes.discovery import (
        build_workspace_inspector,
        discover_workspace_units,
        parse_optional_iso_date,
    )

    try:
        discovered = discover_workspace_units(repo_root)
    except SyntaxError as exc:
        loc = f"{exc.filename or '<unknown>'}:L{exc.lineno or 1}"
        return (
            None,
            f"JBC v1.3 Statutory Stop Gate (SYNTAX_ERROR at {loc}): {exc.msg}. "
            "Repair invalid source syntax before completing your turn.",
        )
    if not discovered:
        return None, None
    permit = _load_stop_hook_permit(repo_root, explicit_permit)
    ref_date = parse_optional_iso_date(as_of)
    inspector = build_workspace_inspector(repo_root, discovered)
    return _inspect_stop_workspace_changes(repo_root, discovered, inspector, permit, ref_date), None


@jezz_callable
def format_stop_violation_summary(report: InspectionReport) -> BoundedText:
    """Format the JBC v1.3 Stop-gate violation header and bounded finding list."""
    violations = report.unwaived_violations()
    shown = violations[:_MAX_STOP_HOOK_FINDINGS]
    lines = [
        f"JBC v1.3 Statutory Stop Gate (RED_TAG — {len(violations)} unwaived violation(s) "
        "in modified workspace files):",
    ]
    for finding in shown:
        loc = f"{finding.location.file_path}:L{finding.location.line}"
        lines.append(
            f"- {finding.code_id} ({loc}): {finding.message} -> Fix: {finding.remediation}"
        )
    extra = len(violations) - len(shown)
    if extra > 0:
        lines.append(f"- ... (+{extra} additional violation(s))")
    return "\n".join(lines)
